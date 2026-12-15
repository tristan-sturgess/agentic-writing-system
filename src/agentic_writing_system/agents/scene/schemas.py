"""Structured replies for the outline, the critique, and one rewrite."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

_FORBID = ConfigDict(extra="forbid")


class SceneOutline(BaseModel):
    """The outline the draft follows. It is not stored."""

    model_config = _FORBID

    outline: str = Field(description="The outline of the scene. Not the prose.")


class SceneAnnotation(BaseModel):
    """One span of the draft, and what the rewrite should do with it."""

    model_config = _FORBID

    quote: str = Field(description="A quote copied exactly from the draft.")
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
            "Quotes copied exactly from the draft, each with an instruction. "
            "Empty when the scene is finished."
        ),
    )


class ScenePassAnnotation(BaseModel):
    """One passage of one section, for the critique of a joined scene."""

    model_config = _FORBID

    unit_id: str = Field(description="The section this quote is copied from.")
    quote: str = Field(description="A quote copied exactly from that section.")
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
            "Passages in the sections, each naming its section. Empty when "
            "the scene is finished."
        ),
    )


class SceneRewrite(BaseModel):
    """The text that replaces one quote."""

    model_config = _FORBID

    replacement: str = Field(
        description="The text that replaces the quote, in the voice of the draft."
    )
