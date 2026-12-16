"""The resolved model, and the one place an agent is built.

Code outside this module does not build a chat model from a config, and a
binding does not hand its model out. An agent is built when it is needed, so
a saved config edit is what the next build uses.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, cast

import httpx
import openrouter
from langchain.agents import create_agent
from langchain.agents.middleware.types import AgentMiddleware
from langchain.agents.structured_output import ResponseFormat
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.tools import BaseTool
from langchain_openrouter import ChatOpenRouter
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Checkpointer

from agentic_writing_system.agents.call_logging import CallLogMiddleware
from agentic_writing_system.agents.context import AgentContext
from agentic_writing_system.agents.prefix import PrefixMiddleware
from agentic_writing_system.agents.retry import model_retry_middleware
from agentic_writing_system.call_log.store import CallLogStore
from agentic_writing_system.model_configuration.configs import ModelConfig
from agentic_writing_system.stores.config_store import ConfigStore
from agentic_writing_system.stores.secrets_store import SecretsStore

# What `create_agent` accepts for `response_format`: a strategy, a schema
# type, a raw dict schema, or nothing.
type ResponseSchema = ResponseFormat[Any] | type[Any] | dict[str, Any] | None

type ChatModelFactory = Callable[[ModelConfig, str], BaseChatModel]


class MissingApiKeyError(Exception):
    """No OpenRouter API key is stored for this user.

    The message names the user and never contains a key.
    """

    def __init__(self, user_id: str) -> None:
        self.user_id = user_id
        super().__init__(f"No OpenRouter API key is set for user {user_id!r}.")


def openrouter_chat_model(config: ModelConfig, api_key: str) -> BaseChatModel:
    """The chat model for one config.

    This is the only place a config becomes a chat model. Temperature, max
    tokens, and reasoning effort are passed only when the config sets them.
    The SDK client is built with retries off, and `max_retries` stays 0 so
    the model field says the same thing.
    """
    return _openrouter_chat_model(config, api_key)


def _openrouter_chat_model(
    config: ModelConfig,
    api_key: str,
    *,
    client: httpx.Client | None = None,
    async_client: httpx.AsyncClient | None = None,
) -> ChatOpenRouter:
    """Build the chat model, with HTTP clients only when a test injects them."""
    kwargs: dict[str, Any] = {}
    if config.temperature is not None:
        kwargs["temperature"] = config.temperature
    if config.max_tokens is not None:
        kwargs["max_tokens"] = config.max_tokens
    if config.reasoning_effort is not None:
        kwargs["reasoning"] = {"effort": config.reasoning_effort}
    return ChatOpenRouter(
        model=config.model,
        api_key=api_key,
        max_retries=0,
        client=_openrouter_client(api_key, client=client, async_client=async_client),
        **kwargs,
    )


def _openrouter_client(
    api_key: str,
    *,
    client: httpx.Client | None = None,
    async_client: httpx.AsyncClient | None = None,
) -> openrouter.OpenRouter:
    """The SDK client, with retries off.

    In langchain-openrouter 0.3.0, `max_retries=0` leaves the SDK's retry
    config unset, and `chat.send` / `send_async` then install a default that
    retries 5xx and connection errors for up to an hour, below the logging
    middleware. `retry_config=None` is used as-is, and `isinstance(None,
    RetryConfig)` is false, so each model call is one HTTP attempt. The same
    client serves `send`, `send_async`, and both streaming paths.
    """
    return openrouter.OpenRouter(
        api_key=api_key,
        retry_config=None,
        client=client,
        async_client=async_client,
    )


@dataclass(frozen=True, repr=False)
class ModelBinding:
    """A node resolved to a config, and the agents built from that config.

    The chat model stays on the binding. `repr` names the user, the node, the
    config, and the model id, and does not include the API key.
    """

    config: ModelConfig
    user_id: str
    node_id: str
    _model: BaseChatModel = field(repr=False)
    _call_log: CallLogStore = field(repr=False)
    _instance_id: str = field(repr=False)
    _retry_initial_delay: float = field(repr=False)

    def __repr__(self) -> str:
        return (
            "ModelBinding("
            f"user_id={self.user_id!r}, node_id={self.node_id!r}, "
            f"config_id={self.config.id!r}, model={self.config.model!r})"
        )

    def context(
        self,
        *,
        story_id: str = "",
        workflow: str = "",
        workflow_run_id: str = "",
        owner_id: str = "",
    ) -> AgentContext:
        """Attribution for an invoke of an agent this binding builds.

        The user, the node, and the config come from the binding. The caller
        supplies the story and the workflow, which resolution does not know.
        ``owner_id`` is the story's owner when that is not the logging user.
        """
        return AgentContext(
            user_id=self.user_id,
            story_id=story_id,
            workflow=workflow,
            workflow_run_id=workflow_run_id,
            node_id=self.node_id,
            config_id=self.config.id,
            owner_id=owner_id,
        )

    def build_agent(
        self,
        *,
        base_prompt: str,
        tools: Sequence[BaseTool] = (),
        response_format: ResponseSchema = None,
        checkpointer: Checkpointer | None = None,
        stop_check: AgentMiddleware[Any, Any, Any] | None = None,
    ) -> CompiledStateGraph[Any, AgentContext, Any, Any]:
        """The agent for this node: base prompt, tools, prefix, retry, and log.

        Every agent in this codebase is built here. The prefix middleware is
        first and the call log is last, so each attempt is its own record.
        When a caller supplies a stop check, it sits between the prefix and
        the retry. The chat graph always supplies one. The `call` command has
        no tools and passes none, and its list is the prefix, the retry, and
        the call log.
        """
        # `create_agent` overloads on `response_format`, and the middleware
        # list is generic over the context type. The values are what the
        # overloads describe; the casts keep that one call type-checkable.
        middleware: list[Any] = [PrefixMiddleware(self.config.system_prompt_prefix)]
        if stop_check is not None:
            middleware.append(stop_check)
        middleware.append(
            model_retry_middleware(initial_delay=self._retry_initial_delay)
        )
        middleware.append(
            CallLogMiddleware(self._call_log, self._instance_id, self.config)
        )
        return cast(
            "CompiledStateGraph[Any, AgentContext, Any, Any]",
            create_agent(
                self._model,
                tools=list(tools),
                system_prompt=base_prompt,
                middleware=middleware,
                response_format=cast("Any", response_format),
                context_schema=AgentContext,
                checkpointer=checkpointer,
            ),
        )


class ModelBindings:
    """Resolves a node to a binding.

    `chat_model_factory` and `retry_initial_delay` are the test seams. There
    is no agent cache: the next `build_agent` reads the config resolved now.
    """

    def __init__(
        self,
        config_store: ConfigStore,
        secrets_store: SecretsStore,
        call_log: CallLogStore,
        instance_id: str,
        *,
        chat_model_factory: ChatModelFactory = openrouter_chat_model,
        retry_initial_delay: float = 1.0,
    ) -> None:
        self._config_store = config_store
        self._secrets_store = secrets_store
        self._call_log = call_log
        self._instance_id = instance_id
        self._chat_model_factory = chat_model_factory
        self._retry_initial_delay = retry_initial_delay

    async def resolve(self, user_id: str, node_id: str) -> ModelBinding:
        """The binding for this user's node.

        Raises `MissingApiKeyError` when the user has no key, and does not
        build a chat model in that case.
        """
        config = await self._config_store.resolve(user_id, node_id)
        return await self._bind(user_id, node_id, config)

    async def resolve_default(self, user_id: str, node_id: str) -> ModelBinding:
        """The binding for the node's registry default.

        The saved selection is not read. Raises `MissingApiKeyError` when the
        user has no key, and does not build a chat model in that case.
        """
        config = await self._config_store.resolve_default(user_id, node_id)
        return await self._bind(user_id, node_id, config)

    async def resolve_config(
        self, user_id: str, node_id: str, config_id: str
    ) -> ModelBinding:
        """The binding for a named config. The saved selection is not changed."""
        config = await self._config_store.get(user_id, config_id)
        return await self._bind(user_id, node_id, config)

    async def _bind(
        self, user_id: str, node_id: str, config: ModelConfig
    ) -> ModelBinding:
        api_key = await self._secrets_store.get(user_id)
        if api_key is None:
            raise MissingApiKeyError(user_id)
        model = self._chat_model_factory(config, api_key)
        return ModelBinding(
            config=config,
            user_id=user_id,
            node_id=node_id,
            _model=model,
            _call_log=self._call_log,
            _instance_id=self._instance_id,
            _retry_initial_delay=self._retry_initial_delay,
        )
