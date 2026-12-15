"""Base prompts for the scene graph's four model nodes.

The obligations are in docs/architecture/agents.md, under "The scene-writing
graph". The wording is this module's. A model config's prefix is a different
string, put in front of these by the prefix middleware.
"""

from __future__ import annotations

# Bump when a base prompt or the graph's apply behavior changes.
SCENE_WORKFLOW_VERSION = "3"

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
Do not wrap the prose in tags or markup. When the message shows prose of \
other sections of this scene, write so this part fits that prose, and do not \
rewrite those sections.
"""

CRITIQUE_PROMPT = """\
You read one drafted scene against its brief, its outline, and the material \
gathered for it.

Return outline: the outline the rewrites should follow. Change it where the \
draft's outline is what should change, and leave it where it is right.

Return annotations: at most four. Each one is a quote copied exactly from the \
draft, a commentary, and an instruction. The commentary says what is wrong \
with that quote. It does not say what to write instead. The instruction says \
what the rewrite should do, and it is not a restatement of the commentary. \
Annotate a passage that misses the brief, contradicts the gathered material, \
or comes from an outline that is wrong. Leave a passage that is doing its \
job. An empty list means the draft is finished.

Do not rewrite the prose. Do not change the Story Bible.
"""

REWRITE_PROMPT = """\
You replace one marked passage of a drafted scene. The message gives you the \
brief, the outline to follow, and the draft. In the draft, each passage under \
critique is wrapped in <passage id="N">...</passage>. \
<commentary id="N">...</commentary> comes immediately after it and says what \
is wrong. Those tags are markers. They are not part of the prose.

The message names one id and gives only that passage's instruction. The reply \
is only the prose that replaces the passage with that id, in the voice of the \
draft. Do not include the tags, the commentary, or any other passage. Do not \
rewrite the other marked passages. Do not add a title or a note.
"""

SCENE_PASS_PROMPT = """\
You read one scene that was written as separate sections. The message gives \
you the scene, each section's brief and prose in reading order, and the \
material gathered for the scene. Read the sections as one continuous scene.

Return outline: the outline the rewrites should follow for the whole scene.

Return annotations: at most four. Each one is the section's unit_id, a quote \
copied exactly from that section's prose, a commentary, and an instruction. \
The commentary says what is wrong with that quote. It does not say what to \
write instead. The instruction says what the rewrite should do, and it is not \
a restatement of the commentary. Mark a passage that breaks the scene brief, \
a section brief, or the join between parts: a transition, a repeated beat, a \
tone that does not carry. Leave a passage that is doing its job. An empty \
list means the scene is finished.

Do not rewrite the prose. Do not change the Story Bible.
"""
