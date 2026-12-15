"""Structured replies for the outline and the critique."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

_FORBID = ConfigDict(extra="forbid")


class SceneOutline(BaseModel):
    """The outline the draft follows. It is not stored."""

    model_config = _FORBID

    outline: str = Field(description="The outline of the scene. Not the prose.")


class SceneAnnotation(BaseModel):
    """One span of the draft: what is wrong with it, and what to do about it."""

    model_config = _FORBID

    quote: str = Field(description="A quote copied exactly from the draft.")
    commentary: str = Field(
        description="What is wrong with that quote. Do not say what to write instead."
    )
    instruction: str = Field(description="What the rewrite should do to that quote.")


class SceneCritique(BaseModel):
    """The outline the rewrites follow, and up to four annotations."""

    model_config = _FORBID

    outline: str = Field(
        description=(
            "The outline the rewrites should follow. Changed where the draft's "
            "outline should change, and unchanged where it is right."
        )
    )
    annotations: list[SceneAnnotation] = Field(
        default_factory=list,
        description=(
            "Quotes copied exactly from the draft, each with what is wrong and "
            "what the rewrite should do. Empty when the scene is finished."
        ),
    )


class ScenePassAnnotation(BaseModel):
    """One passage of one section, for the critique of a joined scene."""

    model_config = _FORBID

    unit_id: str = Field(description="The section this quote is copied from.")
    quote: str = Field(description="A quote copied exactly from that section.")
    commentary: str = Field(
        description="What is wrong with that quote. Do not say what to write instead."
    )
    instruction: str = Field(description="What the rewrite should do to that quote.")


class ScenePassCritique(BaseModel):
    """The outline and annotations for a scene read as one stretch."""

    model_config = _FORBID

    outline: str = Field(
        description="The outline the rewrites should follow for the whole scene."
    )
    annotations: list[ScenePassAnnotation] = Field(
        default_factory=list,
        description=(
            "Passages in the sections, each naming its section, what is wrong, "
            "and what the rewrite should do. Empty when the scene is finished."
        ),
    )
