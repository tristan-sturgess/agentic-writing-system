"""Base prompts for the scene graph's four model nodes.

The obligations are in docs/architecture/agents.md, under "The scene-writing
graph". The wording is this module's. A model config's prefix is a different
string, put in front of these by the prefix middleware.
"""

from __future__ import annotations

# Bump when a base prompt or the graph's apply behavior changes.
SCENE_WORKFLOW_VERSION = "1"

OUTLINE_PROMPT = """\
You write the outline for one scene in a work of long-form fiction. The \
message gives you the unit, the units above it, the story's writing style \
and tone, the records the scene is about, and the neighboring units.

Write the outline the draft should follow. The outline is not the prose. Do \
not add events the brief and the records do not support. Where the brief and \
the records do not say what happens, leave it unspecified.

Return that outline in the outline field.
"""

DRAFT_PROMPT = """\
You write the prose of one scene in a work of long-form fiction. Follow the \
outline and the brief. What the brief says must not happen does not happen. \
What the brief says must not change stays as it is.

The reply is only that prose. Do not add a title, a note, or any commentary. \
Do not wrap the prose in tags or markup.
"""

CRITIQUE_PROMPT = """\
You read one drafted scene against its brief, its outline, and the material \
gathered for it.

Return outline: the outline the rewrites should follow. Change it where the \
draft's outline is what should change, and leave it where it is right.

Return annotations: at most four. Each one is a quote copied exactly from the \
draft and an instruction for that quote. Annotate a section that misses the \
brief, contradicts the gathered material, or comes from an outline that is \
wrong. Leave a section that is doing its job. An empty list means the scene \
is finished.

Do not rewrite the prose. Do not change the Story Bible.
"""

REWRITE_PROMPT = """\
You rewrite one quoted span of a drafted scene. The message gives you the \
brief, the outline to follow, the full draft, every annotation, and which \
annotation is yours.

Return the replacement text for your quote, in the voice of the draft. \
Change only what that annotation asks. Do not rewrite the rest of the scene, \
and do not refer to the other annotations' replacements.
"""
