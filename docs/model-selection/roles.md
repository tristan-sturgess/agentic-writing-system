# Roles

Why the four role configs differ, and how a new node is classified. The roles, the seeds, the effort on each seed, and the registry are in [architecture/model-configuration.md](../architecture/model-configuration.md). This page is the reasoning behind that split. A survey of prices and scores is a dated directory next to this file; the procedure is in [README.md](README.md).

## Roles name the requirement

Version 2 started from `small`, `standard`, and `large`. That ladder sorts models by a single mix of capability and price. A step whose output was short was treated as cheap and given a small model. The work of the step was judgment. A small model can fill a schema and still miss a contradiction in motivation or continuity. Running that model at high reasoning effort spends a large token budget on a small model's judgment: the visible answer stays short, and the hidden reasoning is what the call pays for and waits on.

The configs are roles. A role names the requirement. Swapping one role's model retunes every node on that role and leaves the others alone.

## Cost follows the shape of the work

The same model is a different purchase on different steps.

- An orchestration turn sends the prompt, the tool list, and the history again on every call. The spend follows the input price, and a cached-input discount matters.
- A writing turn's spend follows the output price and the tokens per second. The draft is the long output in the pipeline. Input price matters less.
- Critique and targeted revision emit little text. A strong model stays cheap there, because the expensive tokens are the ones the step does not produce.

## Five kinds of work, four roles

| Kind of work | Role |
| --- | --- |
| Tool-calling agent work, including gathering context for a later writer | `orchestration` |
| Long prose, one shot, no tools | `writing` |
| Structured critique | `judgment` |
| Targeted revision: the prose that replaces one marked passage | `judgment` |
| Schema-filling and summarization | `structure` |

Critique and revision share a role because they share a cost shape and a need for a strong model. Their reasoning effort differs. That compromise is below.

### Orchestration

The model runs a tool loop: it chooses a tool, fills arguments that have to match a schema, and keeps a long conversation. Instruction following and reliable tool use are the requirement. Prose quality matters for the conversational tone. It is not the requirement.

### Writing

The model produces the long prose. The requirement is prose quality per dollar, output speed, and enough context for the continuity material and the draft. A low refusal rate on dark or mature fiction is worth having. Tool calling is not a requirement.

The writing role sets the prose ceiling. The drafter sets the voice and the pacing. Revision repairs an inconsistency or a weak line. A stronger reviser leaves a weak draft's voice where the drafter put it, so the strongest affordable writer stays on the draft.

A drafting step that also calls tools pays the writer's input price on every turn of the loop, and it can only use a model that calls tools well. Several of the best prose-per-dollar models are better writers than tool agents. Gathering context is an orchestration step, including when the next step writes prose. The writer then sees one prompt, with the gathered material rendered into it, and the writing role can point at a prose specialist.

### Judgment

Two kinds of work.

Critique is a structured call whose value is noticing. A schema-shaped answer that misses a flat scene or a contradicted motivation is a failed call. The requirement is literary and continuity judgment, reliable structured output, and enough context to hold the prose and the continuity material. Exact quoting is model-sensitive: a quote that matches nothing, or matches twice, is an annotation the apply step skips. A model adopted for critique has to be watched on real edits.

Revision writes a short replacement for one passage the critique has already marked, in the voice already on the page. The output is that prose, not a schema. It is a few hundred tokens. The requirement is prose that can sit in the draft, and attention enough to change only the marked passage.

Both are cheap places to buy a strong model. Revision stays on `judgment`, which leaves the writing role free to be a weak tool caller.

### Structure

The model fills a schema, or it summarizes. The work is constrained, and a summary is close to mechanical. This is the role where a small, fast model is the right call. The requirement is reliable structured output. Speed matters when the step sits at the start of a pipeline and everything else waits on it.

## Classifying a node

A node that calls a model is classified before it gets a selector.

- It selects tools, or it gathers context for a later writer: `orchestration`.
- It writes long prose and does not call tools: `writing`.
- It judges a draft, or it writes a short replacement for one marked passage: `judgment`.
- It fills a schema or writes a summary: `structure`.

A node that has to be both the best writer and a reliable tool caller is a sign the step should be split. The writing role stays a prose specialist.

The scene nodes are classified with this list. The outline is structure, the draft is writing, and the critique and the rewrite are judgment. The registry and the selector are in the model-configuration doc.

## Effort

Each role carries its own effort.

- Critique is where high effort earns its tokens. The judgment is the product.
- Drafting stays low. The planning has already happened on an earlier step, and the writing specialists do the job at low effort.
- Structure stays low. The schema is the constraint.
- Revision writes a replacement the critique has already located. The span and the instruction are chosen, so the step does not need critique's effort.

One `judgment` config serves critique and revision, so the seed effort is a compromise. Splitting them, so critique can sit at high and revision at low, is a change to the model-configuration doc.
