"""The checkpointer helper opens checkpoints.sqlite and closes it again."""

from __future__ import annotations

from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import START, MessagesState, StateGraph

from agentic_writing_system.stores.checkpointer import open_checkpointer


async def test_a_second_open_finds_the_first_threads_messages(tmp_path: Path) -> None:
    path = tmp_path / "data" / "checkpoints.sqlite"
    path.parent.mkdir()
    config: RunnableConfig = {"configurable": {"thread_id": "thread-1"}}

    async def remember(state: MessagesState) -> dict[str, list[AIMessage]]:
        del state
        return {"messages": [AIMessage(content="kept")]}

    builder = StateGraph(MessagesState)
    builder.add_node("remember", remember)
    builder.add_edge(START, "remember")

    async with open_checkpointer(path) as saver:
        graph = builder.compile(checkpointer=saver)
        await graph.ainvoke({"messages": [HumanMessage(content="hello")]}, config)

    assert path.is_file()
    async with open_checkpointer(path) as saver:
        graph = builder.compile(checkpointer=saver)
        state = await graph.aget_state(config)

    texts = [message.text for message in state.values["messages"]]
    assert texts == ["hello", "kept"]
