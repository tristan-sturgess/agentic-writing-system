# Evaluations

This is how a prompt, model, or workflow change is judged, and what that run cost. The logging doc owns the call record. This doc cites those records. It does not capture a prompt a second way. The agents doc owns the workflows this scores. The persistence doc owns the story commit and the call-log retention rule. This doc owns the fixture, the set, the batch, the run, the scores, the comparison, the export, and the history.

## What is scored

| Target | When | What the score is about |
| --- | --- | --- |
| Story Bible construction | The first runs | Three dimensions on the bible the run wrote, in [The judge](#the-judge). The first fixtures name this target only. |
| Story arcs | When a fixture names the `arc` target | Three dimensions on the arcs and their Events. The rubric is specified. The first suite does not run it. |
| Prose | When a fixture names the `prose` target | Three scene dimensions. The scene fixtures name this target. |
| Cost and latency | Every run, from the first | Not a quality score. Stored on the same run, from the cited call records, so a gain sits next to its price. |

A fixture names the judge targets it wants. The first fixtures name `bible` only. Scoring a second target does not mean running the fixture again. An arc fixture is judged as arcs only when it names that target, and as the bible only when it names that one.

Plot structure is these arcs and the Events they organize. Story-bible updates are the construction scores. A dangling reference is not a judge dimension: a commit already refuses one, so a bible that saved has none. That rule is a check. A contradiction saves, and nothing in the model detects it, as the Story Bible doc says. An unintended clash is the judge's concern. A belief that conflicts with another belief, or a fact the brief left unspecified, is not a clash.

Every run also runs deterministic checks. Those checks call no model. They read the saved bible and the tool results, and they pass or fail. The first checks are tool-call validity, id handling, and the fixture's expectations, in [Checks](#checks). The judge does not repeat them. A structurally valid bible can still be a weak arc, and that split is the point of having both.

A presence question the expectations cannot state is a probe, in [Presence probes](#presence-probes). The probe reads an extract of the bible and asks a small model whether a fact is present or absent. It passes or fails. It is not a check, because a check calls no model, and it is not a score, because it has no 1–5 dimension.

## The gap this closes

Version 2 stored every model call and had no repeatable comparison. A plot went through `plan_plot`: a nested tool loop that blocked the chat turn, allowed one write per message, and ran an intimacy interpretation on each write. That multiplied calls for a plot version 3 writes directly, on the arc chat, with no interpretation step. Those call counts are the problem the log could already show. This workflow records its own cost, in total and per step. It does not inherit a target from that loop.

A comparison here is two runs of one fixture. A prompt change is a workflow version change, so the pair can differ in version, in model, or in both.

## A fixture

A fixture is one task, stored as application data, scoped to the user who wrote it. It is not a story.

| Field | Role |
| --- | --- |
| `fixture_id` | Stable id. |
| `version` | Integer, starting at 1. |
| `user_id` | Owner. |
| `title` | Name shown in the list. |
| `starting_document` | A story document, or an empty one. |
| `messages` | The user turns, in order. |
| `note` | What this fixture is for. |
| `workflow` | Which workflow this task is for: `chat`, `narrative`, or `scene`. |
| `judge_targets` | Which rubrics to run. The first fixtures list `bible`. Empty means the run is not judged. |
| `expectations` | Deterministic predicates, in [Checks](#checks). Each may name the message it follows. |
| `probes` | Presence questions, in [Presence probes](#presence-probes). Each may name the message it follows. |

A version is immutable. Changing the description, the starting document, a message, the workflow, the judge targets, the expectations, or the probes inserts a new version. Old runs keep the version they used. The writer model is not a field. A model swap is another run of the same version.

The first suite is three bible-construction fixtures on `chat`, each with judge target `bible`. One names three characters, a quoted property, and a relationship, and checks them by the normalized match. One asks for three characters and a place without names, checks the counts, and asks a probe whether the entities are characters and a place and whether two characters are in a relationship. One sends two messages: the names, then a change, and checks after each message. The files live in `samples/evals/`. A command loads them with `put_fixture`. A changed file inserts a new version. It does not overwrite.

The narrative planner adds two fixtures on `narrative`. They name no judge target. The checks are the record of whether the units landed. One starts from a document with named events and asks for acts and scenes that depict them. It checks that a leaf depicts each of those events. A section is a leaf, so a scene with sections depicts an event when one of its sections names it. `no_prose` checks that the planner wrote no scene text. One sends two messages: a structure, then a change to one scene's brief, and checks that the brief contains the phrase after the second message. A rubric for the unit structure is not part of this design. [future-work.md](../future-work.md) holds it.

The scene graph has fixtures on `scene`, each with judge target `prose`. The starting document is a bible and one leaf with a brief. The messages are empty. The scene run's check is `prose_only`. Two are the harbor pair: a conversation between two named people in which a stated thing happens, and an interpersonal conflict. The rest are two sets that differ in where the facts a scene has to honour are stored.

Scenes: facts on the notes holds fourteen. Five have a consistent bible and ask for an interior, an action, an atmosphere, a long brief, or a brief that is only the occasion. Five ask for a different genre or writing style. Four plant one fault: two claims about a life that contradict, a brief that contradicts the records, a brief that requires and forbids the same line, and a secret two people keep from a third. The writing style does not tell the writer which of the contradictory claims to keep, and it does not say how a brief that departs from the records should be resolved. The envelope's brief is the handover. Its hard-boiled register is stated only in the writing style. The claims a scene is meant to read are on the subjects' notes and on the events the scene names, and the same claims are stored again as properties and assertions. This set measures the writer on material it is handed: the gather passes the subjects' notes to the scene run, and it does not pass their properties or assertions.

Scenes: facts in the records holds scenes whose bible is shaped like one the arc planner writes. An entity's notes are a short description. The facts that decide how the scene should be told are properties, assertions, past events, and the framing, and the bible also holds records the scene does not need. The facts change how a scene plays out, not what happens in it. The brief guarantees the situation a fact is about, and the fact asks for something a writer would not do by default: a reaction a character always has, a physical trait, a way of speaking, a manner between two people, what one of them does not know, a past event that marks a person or a place, a detail of a place, and a tone or a theme the framing sets. The fixtures are graded by how far the fact sits from the unit's subjects: a property of a subject, an assertion that names a subject, an event that an assertion links to a subject, and a fact on an entity that is not a subject. Some are twins of a fixture in the first set: the same scene and brief, with the facts moved from the notes into records and the notes cut down. A twin is compared with its pair by reading their scores side by side. The harness does not pair them. This set measures the scene run's use of the bible, the gather included, and it scores low while the gather passes only the subjects' notes. That is the point of it: the score should move when the gather changes.

`samples/evals/sets/manifest.json` names the two sets, and `eval load` ensures them. A fixture that names a scene with sections is not part of this suite. One description is not a suite. A prompt can be tuned to it and look improved. A full multi-scene story, the end-to-end case, waits in [future-work.md](../future-work.md).

The suite grows toward ten bible and arc fixtures, and that ten is a regression set rather than a benchmark. It is not this implementation. Five ask for arcs from an empty bible: a character change, a relationship, an external conflict, a mystery, and a subplot that is meant to stay unresolved. Those name the `arc` target, which this implementation does not run. Five ask for Story Bible construction: a character, a location, relationships and assertions, an event together with a state update, and a change that has to stay consistent with facts already stored. The last two of those start from a document. The rest can start empty. The briefs leave some facts unspecified, and at least one allows a genuine conflict of belief, so a judge is not pushed to reward extra specification.

## A run

A run is one execution of a named workflow version against one fixture version. The runner does not build the agent's prompt. It calls the workflow adapter registered for the fixture's `workflow`. The runner does not add an instruction of its own.

`chat` and `narrative` are the chat agents the product uses, each with its own base prompt, its own tools, and the same recursion limit. The runner creates a conversation of that workflow on the evaluation story and sends the fixture's messages in order, one invoke at a time.

`scene` runs the scene graph once, on the one unit the starting document names for it. A scene fixture has exactly one leaf, a scene with no sections. A fixture that names a scene with sections is not part of this suite. The runner creates no conversation. The fixture's messages are empty.

It differs from a writing session in three ways. It creates a new story owned by the evaluation user in [persistence.md](persistence.md). An empty starting document is that story as `create` returns it. Any other starting document is one commit of that document, under the same rules as any commit, with source `eval` and the run's `workflow_run_id`, so the story's history shows where the fixture ended and the agent's work began. The runner does not write framing the fixture left empty. It mints a `workflow_run_id` and passes it on every invoke.

The logging context on those invokes is the launching user's `user_id`, the new story's `story_id`, the fixture's `workflow`, the node, the resolved `config_id`, and that `workflow_run_id`. A chat invoke's node is `chat` or `narrative`. A scene invoke's node is the step's. The story's owner on that context is the evaluation user, and the writes land as that owner. The call record stays on the launching user, so the calls stay in the writer's log. An interactive turn still leaves the workflow run id empty, because there the turn is the run. The logging doc is why the eval caller mints one: the calls of one run are grouped by it.

The writer model is the registry default for the writer node, unless the launch names a config. The writer node is `chat`, `narrative`, or `scene_draft`. Naming a config overrides that node and does not change the saved selection. On a scene run the outline, critique, and rewrite nodes use their registry defaults unless the launch names a config for that node, so a comparison of draft models holds them fixed when those configs are omitted. An unnamed node uses the default-only resolve in the model-configuration doc. A named config is that id. The caller builds the node from its binding. The prefix on the binding applies, as on any other call. The run row stores the writer node's binding. An empty judge list or an empty probe list is one binding at that node's default.

| Field | Role |
| --- | --- |
| `eval_id` | This run's key. |
| `user_id` | Owner. The launching user. |
| `status` | `running`, then `success`, `error`, or `cancelled`. |
| `fixture_id`, `fixture_version` | The task. |
| `fixture_messages`, `starting_document` | The copy that was executed. |
| `workflow`, `workflow_version` | The workflow and the version string it published. The names are `chat`, `narrative`, and `scene`. |
| `base_prompt_hash` | SHA-256 of the base prompt's UTF-8 bytes, before the prefix. |
| `config_id`, `model`, `temperature`, `max_tokens`, `reasoning_effort`, `prefix_hash` | The resolved binding. `prefix_hash` is SHA-256 of the prefix's UTF-8 bytes, and of the empty string when the config has no prefix. |
| `story_id`, `thread_id` | The story created for the run, and the conversation when the workflow is a chat. A scene run has no conversation, and `thread_id` is empty. They belong to the evaluation user. The story is removed when the run finishes, and the conversation with it when one was created. |
| `workflow_run_id` | The id passed to every invoke. The logging doc's grouping key. |
| `bible_before`, `bible_after` | Copies of the story document. The commit history records changes, not whole documents, and a copy is simpler to compare and survives a history cap. |
| `workflow_call_ids` | The model-call `call_id`s of this `workflow_run_id`. |
| `usage` | Totals and a per-step breakdown, read from those calls. Cost is the total and the cost of each step. |
| `price_snapshot` | The prices the cost estimate used. |
| `tool_summary` | Counts from the tool records: tool calls, error results, and fixture messages that produced no tool call. Not a score. A corrected error still passes `tool_calls`. |
| `checks` | Pass or fail from the deterministic checks, written when the run finishes. |
| `probes` | Pass or fail from the presence questions. Empty when the fixture asked none. |
| `scores` | The judge's scores. Empty until the judge has run. A person can add a score on the same dimension. |
| `comment` | Optional text the launch sent. A summary of uncommitted changes goes here. The service does not read the diff. Empty when the launch sent none. |
| `base_commit` | The commit the launch sent. Empty when the launch sent none. Use current commit asks the service for `git rev-parse HEAD` in its working directory, and the launch sends that string. The stored value is the string the launch sends. If git fails, the field stays empty. |
| `batch_id` | The batch this run belongs to. Empty on a single-fixture run. |
| `instance_id`, `started_at`, `finished_at`, `duration_ms`, `error` | Wall clock from start to finish. `error` is the exception text. |

The version string is declared beside the base prompt. It changes when the base prompt or the tool behavior changes. For the scene graph the string is the graph's, and the hash is of the four node prompts joined in the order outline, draft, critique, rewrite. The hash makes a prompt change visible when the string was not bumped. A tool change that forgets the bump is not something the hash can see. The string is the label a comparison uses.

`bible_before` is the document once the fixture's starting state is in place, and before the first message or the scene run. `bible_after` is the document when the last invoke returns, including when the run then ends in error or is cancelled. The comparison reads the copies. When the run reaches a terminal status, the runner deletes that story, and its conversation and thread when the run created them. A run that is still going keeps the story until then. The writer's story list does not include it, because the writer does not own it. Each run deletes only the story whose id it stored. A delete of any other id, including a story the writer started, is refused.

Status is `success` when the workflow returns: every message was sent and each invoke returned, or the scene graph returned. A draft that does not finish, and an empty reply, end the scene graph in error, as the agents doc says, so the run's status is `error` and the unit is unchanged. Status is `error` when an invoke raises, and `cancelled` when the operator stops the run. A stop uses that workflow's cancel, at a superstep boundary. Commits that landed stay in the story and in `bible_after`. A run left `running` because the process died is shown as interrupted under the same instance rule as a call record. The stored status stays `running`.

Quality is not a status. A failed check does not change it. An unscored run is still a finished run.

## A set

A set is the user's named, ordered list of fixtures. It does not own them. Removing a fixture from a set leaves the fixture. Deleting a set drops the set and its membership. It does not drop the fixtures or past runs. A fixture may sit in more than one set.

| Field | Role |
| --- | --- |
| `set_id` | Stable id. |
| `user_id` | Owner. |
| `title` | Name shown in the list. |
| `note` | What this set is for. |

Membership stores `fixture_id` and `position` only. It does not store a version. A launch of the set uses each fixture's latest version. The run row records the version that run executed.

`eval load` ensures the sets named in `samples/evals/sets/manifest.json`. When a set with that title already belongs to the user, load restores its note and replaces its membership with the file's order. A set under any other title is left as it is, including one the writer created, renamed, or emptied. The next load restores a suite set the writer has edited. Deleting a suite set and loading again creates it once more.

## A batch

A set launch or a run-all is one batch. Run all launches every fixture the user has, including a fixture that sits in no set. The batch stores the fixture ids it started with, in order, so a later edit to a set does not rewrite that launch. A set launch stores the membership order and that set's id. A run-all stores the user's fixtures in fixture id order, and no set id.

The service starts the first fixture, and starts the next only when that run ends `success` or `error`. The runs do not overlap. Stop cancels the run in progress and does not start the rest. `cancelled` is that stop. One batch at a time per user. A second batch while one is running is refused. A batch left `running` because the process died is shown as interrupted, the same way a run is, and it does not start the rest. It does not count as the one running batch, so the next launch is not blocked. A single-fixture run is not a batch.

Each run in the batch copies the same optional comment and the same optional base commit.

| Field | Role |
| --- | --- |
| `batch_id` | This batch's key. |
| `user_id` | Owner. The launching user. |
| `set_id` | The set, when the launch was a set. Empty on a run-all. |
| `fixture_ids` | The ordered fixture ids the launch started with. |
| `comment`, `base_commit` | Shared by every run in the batch. The same rules as on a run. |
| `config_id`, `judge_config_ids`, `probe_config_ids`, `outline_config_id`, `critique_config_id`, `rewrite_config_id` | The configs the launch named. Naming one does not change the saved selection. Empty uses that node's registry default, as on a single run. The outline, critique, and rewrite ids apply to a scene run. A chat or narrative launch that names one is refused. |
| `status` | `running`, then `finished` or `cancelled`. `finished` is the last fixture ending `success` or `error`. `cancelled` is a stop, or the current run ending `cancelled`. The stored status stays `running` when the process dies, and the read reports the batch as interrupted. |
| `next_index` | The index in `fixture_ids` of the fixture that is running, or that will run next. The ids before it have reached `success` or `error`. The ids after it are waiting. |

## Checks

The runner writes the checks when the workflow returns, before the judge runs. A check reads `bible_after`, the tool records whose parent is one of the cited model calls, and the story's commit history for the run's thread. The logging doc defines the tool record. The persistence doc defines the commit record, and its `tool_call_id` is the tool record's `tool_call_id`, so each tool call is matched to the commit it made, or to no commit. A check calls no model.

| Field | Role |
| --- | --- |
| `check_id` | Key, unique on the run. |
| `name` | The check. |
| `after_message` | The 1-based message this check followed. Empty when the check is of the whole run. |
| `status` | `pass` or `fail`. |
| `detail` | What failed. Empty on a pass. |

A check lines up with another by name and `after_message`. `tool_calls` and `id_handling` run on every `chat` and `narrative` run, and both leave `after_message` empty. A `narrative` run also runs `no_prose`. A `scene` run runs `prose_only`. The fixture's expectations are further checks of this same shape. A failed expectation does not stop the later messages, and it does not change the run's status. A scene run has no messages, so its checks leave `after_message` empty.

`tool_calls` passes when every tool call the model requested names a tool that call offered, a success result from a write tool with a null `commit_id` has no commit, a success result that reports a `commit_id` has exactly one commit with its `tool_call_id` and that commit's `changes` match what the result reported, every error result has no commit, and no string in any commit's after-image contains a tool-call tag. A record a later turn deleted still has its commit, so the check does not depend on the record surviving to `bible_after`. The agents doc refuses leaked markup before the commit. This check is the run's record of that rule.

`id_handling` passes when an unknown id comes back as an error result that names the legal ids and has no commit, a create's commit holds the id the tool result returned rather than one the model supplied, and an update, a delete, or a reference names an id that existed at that commit. A reference in `bible_after` that does not resolve fails the check.

`no_prose` passes when every unit's `prose` in `bible_after` is empty.

`prose_only` passes when `bible_after` differs from `bible_before` only in the prose of the units the run writes, each of those is non-empty, and none contains a tool-call tag. On a scene with no sections, and on a section, that is the one unit. On a scene with sections, it is those sections, and the scene's own prose is unchanged. The briefs, the subjects, and every other record match.

A tool error the model then corrects is a pass. The check is that the tool told the truth and the bible matches it. The check is not that the model's first attempt was perfect. The run's `tool_summary` is where that error still shows: the count of error results, beside the count of tool calls and the count of fixture messages that produced no tool call.

Expectations are predicates on the fixture. The runner evaluates each one against the live story after the message it names, or after the last message when it names none, and writes the check when the run finishes. It does not store another bible copy for the intermediate story. `bible_before` and `bible_after` stay the run's two copies.

A name, a title, or a phrase matches after the same normalization, applied to both sides: Unicode casefold, accents stripped, punctuation dropped, whitespace collapsed. "Mara", "MARA", and "Mara." match. "Mara" and "Maria" do not. An edit distance is not used. Short names collide at one character. Two records that normalize to the same name fail the check as ambiguous.

| Predicate | Passes when |
| --- | --- |
| `entity_named` | An entity's normalized name equals the name. |
| `min_entities`, `min_assertions`, `min_events`, `min_arcs`, `min_units` | The bible has at least that many of that kind. |
| `leaf_depicts` | Some unit with no children has a subject whose normalized name or title equals the argument. |
| `unit_brief_containing` | A unit's normalized brief contains the normalized phrase. The brief may be longer. |
| `assertion_linking` | One assertion names every listed entity, names normalized. The statement is not read. Whether it states the relationship is a probe or a judge score. |
| `property_containing` | A property of the named entity has a normalized statement that contains the normalized phrase. The property may be a longer sentence. |
| `event_titled`, `arc_titled` | An event or an arc has that normalized title. |

Entities have no kind, so a count cannot say that an entity is a character. A prompt that names them uses `entity_named`. A prompt that does not uses `min_entities`, and a probe asks what those entities are. The check's `name` is the predicate and its arguments, stable across runs, such as `entity_named:Mara`.

## Presence probes

A probe is a question a predicate cannot state, and that does not need the 1–5 rubric. The unnamed fixture is the case: `min_entities` of four passes when the model writes four places. The probe asks whether three of them are characters and one is a place.

The extract is recomputed from the bible at that message. It is not stored. The call log holds the prompt the model saw. The extract is the slice:

- each entity's name and notes
- each property's entity name and statement
- each assertion's participant names and statement
- each event title and each arc title

Ids, spans, and prose stay out. The prompt tells the model to answer only from the extract, and to treat anything the extract does not show as absent.

| Field | Role |
| --- | --- |
| `probe_id` | Key, unique on the run. |
| `name` | The question. |
| `after_message` | The 1-based message this question followed. Empty when it follows the last message. |
| `status` | `pass` or `fail`. |
| `detail` | The reason, naming a line of the extract. |
| `config_id`, `model` | The resolved probe binding. |
| `call_ids` | The probe's model calls. |

A probe lines up with another by name, `after_message`, and model. The call is one structured call for the fixture's questions, a tool-less agent from the shared builder, on the registry node `probe`. Its default role is `structure`. The model-configuration doc is why that node is registered. An unnamed launch uses the registry default for `probe`, one model. A launch may name other probe configs. Naming one does not change the saved selection. Each config writes its own pass or fail. There is no median of the two. When they disagree, the comparison shows both.

Probe calls use their own `workflow_run_id`. They stay out of the writer run's usage. The comparison shows their cost on its own line. A failed probe does not change the run's status. The probe does not replace the bible judge.

## The judge

The judge is comparative engineering feedback. It asks whether a change made this output more coherent, more faithful to the brief, or more effective, and which stage moved: the arcs, the Story Bible, or, later, the prose. It is not a measure of literary merit, and a small movement on the scale is not a conclusion. Rubric-guided scores can track some human judgments and still disagree with them. They are pulled by the order of the candidates, by length, and by a preference for the judge's own style. The useful result is a regression you can see in the notes, under the same fixtures and the same judge model. The history chart draws one dimension across rubric versions. The score row records which version produced it, and a movement that lands on a new version is a change of the scale as well as of the writing.

Each category has three dimensions, and prose has a fourth, its fidelity to the Story Bible. They are scored independently, from 1 to 5. A strong impression on one does not raise the others. An aggregate is not stored. Dialogue, pacing, imagery, emotional impact, originality, and a general "interestingness" are not dimensions. One is added only when the suite keeps missing a failure those three do not catch. A reader's preference for which scene they would rather continue is a later experiment, kept separate from these scores, and it is not a reason to change the writer until it has been compared with a person's preference.

| Score | Meaning |
| --- | --- |
| 1 | Fundamentally unsuccessful. Serious problems. |
| 2 | Significant problems. Partially successful. |
| 3 | Adequate, and noticeably weak. |
| 4 | Good. Largely successful, with minor weaknesses. |
| 5 | Excellent. The criterion is met very well. |

There is no pass line. A score does not change the run's status.

Arcs, judged as a plan. The artifact is the arcs in `bible_after` and the Events they name. The brief is the fixture's messages. The context is `bible_before`.

| Dimension | Question |
| --- | --- |
| `coherence` | Do the developments form a comprehensible causal or psychological progression? |
| `structure` | Does the arc establish a starting situation, develop it, and reach an endpoint that fits the scope the brief asked for? |
| `narrative_effectiveness` | Does the arc develop the conflict, theme, relationship, or character change the brief asked for? |

An orderly list of Events is not, by that fact, an effective arc. An arc the brief left unresolved is not failed for lacking a final resolution. A structure that departs from a familiar shape is not failed when the brief asked for that departure.

Story Bible construction, judged as structured narrative data. The same three dimensions apply to entities, to events, and to assertions. The prompt names which of those the fixture asked for. Assertions relate entities. Properties stay on entities.

| Dimension | Question |
| --- | --- |
| `instruction_adherence` | Are the requested entities, properties, relationships, events, and details present in the form the brief asked for? |
| `internal_consistency` | Does the result avoid unintended contradictions with itself and with facts already stored? |
| `relevance_and_usefulness` | Is the information useful for the task the brief set, without inventions the brief did not ask for? |

An unspecified fact is not a defect unless the brief required it. Two beliefs that disagree are not an inconsistency when the story is allowed to hold both. The score is about faithfulness and usefulness, not about how much world was invented.

Prose, judged as a scene when the fixture names that target. The artifact is the prose the run wrote, in reading order. For a scene fixture with one leaf, that is the leaf's prose in `bible_after`, and the brief is that unit's brief in `bible_before`. For a scene with sections the artifact is those sections' prose, and the brief is the scene brief together with each section's brief. For the first three dimensions, the context is the records the unit depicts. For `bible_fidelity` it is the whole Story Bible in `bible_before`: the framing fields, `premise`, `tone`, `themes`, and `writing_style` among them, and every record other than the Narrative Units. The outline is not stored, and the judge is not given it.

| Dimension | Question |
| --- | --- |
| `coherence` | Are the events, dialogue, actions, and transitions understandable and consistent with each other? |
| `prose_quality` | Is the prose clear and fluent, and in the style the brief asked for? |
| `scene_effectiveness` | Does the scene do the narrative job the brief set, such as a conflict, a revelation, or an atmosphere? |
| `bible_fidelity` | Does the scene honour the Story Bible: what its records say about the people, the places, and the past the scene shows, and the story's premise, tone, themes, and writing style? |

The scene is not required to have a conventional beginning, middle, and end. The question is whether it does the job it was given.

The first three dimensions judge the scene against itself and its brief. They are not given the writing style or a record the unit does not depict, so a scene that keeps to its brief and contradicts the bible can score well on them. `bible_fidelity` is that check. A fact the scene does not bring into play is not an issue: a scene in which nobody mentions the sea does not show whether Hal leaves the room when someone does. A detail the scene invents that no record contradicts is not an issue. When the brief departs from the records, the brief wins. Prose that follows the brief where it contradicts a record is not an issue, and prose that contradicts the records anywhere else is. A fidelity issue is critical when it changes what happened or who someone is: a character raises what a record says they never mention, knows what a record says they do not know, or is somewhere a record rules out. It is major when the scene brings a fact into play and does not honour it, when it contradicts a stored trait or detail of a person or a place the scene centres on, or when a stretch leaves the tone or the writing style. It is minor when a peripheral detail drifts from its record.

The prose rubric is version 6. The bible rubric and the arc rubric stay version 1. Version 3 keeps the three questions. It separates finding the problems from scoring them. Version 2 asked for the integer first and the reason after it, and told the judge that a 5 names no weakness. A judge that chose 5 then wrote a reason with no weakness in it, and the scores bunched at 4 and 5.

The judge reads the scene once per dimension. Each reading lists the issues on that dimension, and it does not give a score. An issue is a `quote` copied from the prose, empty when the issue is something missing, a `problem` that says what is wrong, and a `severity`:

| Severity | Meaning |
| --- | --- |
| `critical` | It changes what happened, makes the central event impossible, or breaks the job the brief set. |
| `major` | A reader notices it, and the scene is weaker for it, but the job is still done. |
| `minor` | A local slip a reader passes over. |

The prompt for each dimension says what a violation of that dimension looks like at each severity, and what is not a violation: tension the brief or the records left unresolved, a fact nobody specified, an unconventional shape, and a choice the brief allowed. Two issues with the same cause are one issue. A sentence that contradicts the previous sentence is a coherence issue. It is not unresolved tension.

Three rules fix a severity on every dimension, because the readings described a major problem and labelled it minor:

- An issue whose problem says a reader has to stop, pause, reread, or work out something is at least major.
- A minor issue in a passage that carries a beat the brief names is major. The same slip elsewhere stays minor.
- A continuity slip on an object or a person the scene's action centres on is major. A slip on an incidental prop is minor.

The score is a rule on the issues. No model chooses it:

| Score | Issues on that dimension |
| --- | --- |
| 5 | No major or critical issue, and at most one minor. |
| 4 | No critical issue, and either one major or two or more minors. |
| 3 | No critical issue, and two or more majors. |
| 2 | One critical issue. |
| 1 | Two or more critical issues. |

Minor issues can lower a score only from 5 to 4, because how many a reading lists depends on how much it says and on duplicates it did not merge. The worst severity does most of the work. A score whose issues are stored can be recomputed under a changed rule without calling the judge again, and that recompute is a new rubric version. Version 4 is version 3 with its examples made to agree with the severities: version 3 listed a repeated beat that changes what happened, and a duplicated required beat, as major, when a change to what happened is critical. A repeated beat that undoes or contradicts the first is critical. One a reader can reconcile is major. Version 5 adds the three severity rules above. Version 6 takes the writing style out of the first three readings, so `prose_quality` judges the style the brief asks for and no longer the story's, and it adds `bible_fidelity` as a fourth reading. A step that reviews the issues before the rule, merging duplicates or changing a severity with a reason, is not part of version 6. It is added only when the stored issues show the readings duplicate or mislabel often enough to move the scores.

Each category is one structured call, a tool-less agent from the shared builder, on the registry node `judge`. Its default role is `judgment`. The model-configuration doc is why that node has to be registered before a selector is shown. The runner calls it once per target the fixture names, and once per judge config the launch names. An unnamed launch uses the registry default for `judge`, one model. Naming a config does not change the saved selection. A fixture that names `bible` is judged as construction. A fixture that names `arc` is judged as arcs. A fixture that names `prose` is judged as prose. The prose category is the exception to one call: it is one structured call per dimension, the four at the same time, each with its own `workflow_run_id`, and each score cites only its own dimension's call. The first fixtures name `bible` only. A comparison of writer versions holds the resolved judge config fixed: the same `config_id`, the same model, and the same rubric version. Scores made by two judge models do not line up. Each model writes its own score rows. A median and the min–max range across those models, for one dimension of one run, are computed when the comparison is read. They are not stored. A range wider than 1 is a spread to read, not a result, and it is not a winner. The judge's own prompt is a workflow version, the same rule as the writer's. Its calls use their own `workflow_run_id`, are cited on the scores, and stay out of the writer run's usage.

The call is given the fixture's messages, the prior story in `bible_before`, and the artifact for that category. For an arc, the artifact is the arcs, the Events they name, and the entities those Events name. For construction, it is `bible_after`. For prose, the messages are empty, and the artifact is the prose the run wrote together with the brief, as the prose paragraph above says, and the records the unit depicts. The `bible_fidelity` reading is given the framing fields and every record in `bible_before` other than the Narrative Units in place of the records the unit depicts. The call is not given the writer's model, the workflow version, the outline, or records the artifact does not depend on. The prompt carries the three questions, the scale, and these instructions. The wording is the prompt builder's. The obligations are these:

- Score the artifact as it was written, not a revision the judge wishes it were.
- Score it against the genre, style, purpose, and scope the brief asked for.
- Score each dimension on its own.
- Do not reward length, complexity, or extra detail.
- Accept ambiguity, partial specification, an unconventional shape, and tension the brief left unresolved.
- For each dimension, return the integer score and a short reason that names a concrete feature of the artifact. For prose, return that dimension's issues instead, as the prose rubric says, and no score.

The scores and their reasons are the score rows for that category. The reason is the score's `note`. For prose, the note is the issues written out, worst first, or a line that says the reading found none, and the issues are also stored on the row. A score whose note does not match the artifact is not evidence, whatever the integer is.

Before a trend is treated as evidence, a person reads the judge's scores and notes for the suite, and for a few extra runs whose artifact was altered to contain a known fault: a bible missing a named entity, an assertion that clashes with a stored fact, an arc missing a causal link, a scene whose actions contradict each other. The judge's scores should move toward the fault, and the notes should name it. The first calibration is the bible fault and one probe: an extract that lists four places and no characters, asked the unnamed fixture's questions. Those questions should fail, and the reason should name the places. A person can store their own score on the same dimension. The suite is small enough that this review is the calibration. The rubric changes when that review shows a miss, including when the note names a fault and the integer does not move with it. The change is a new rubric version, or a new judge config, and the old scores keep the version they were given. The history chart still draws that dimension as one series.

A pairwise pass is optional, and it does not replace the dimension scores. It takes two writer runs of the same fixture version, hides which version is which, and asks which artifact meets the brief better, whether that preference is decisive or a tie, and what concrete difference explains it. The runner asks twice, with the order reversed. When both orders pick the same run, the result stores that run's `eval_id`. When both call it a tie, the result is `tie`. When the orders disagree, the result is `uncertain`. The record cites both runs, the rubric version, the judge calls, and the reason. Wins, losses, ties, and uncertain pairs sit beside the dimension scores. They are not a second scale.

## Scores

A score is added to a finished run. Adding one does not change the bible copies, the checks, or the usage.

| Field | Role |
| --- | --- |
| `score_id` | Key, unique on the run. |
| `target` | `arc`, `bible`, or `prose`. |
| `subject` | Empty when the score is of the whole artifact, which is the usual case. A record id when the score is of one record. |
| `dimension` | A name from the rubric. |
| `rubric_id`, `rubric_version` | The rubric that defined the dimension and the scale. |
| `value` | An integer from 1 to 5. Empty only when a human scorer declined. |
| `source` | `judge` or `human`. |
| `note` | The judge's reason, naming a feature of the artifact. A human score may leave it empty. |
| `judge_call_ids` | The judge's model calls, when `source` is `judge`. Empty for a human score. |
| `issues` | The issues the judge listed, each with its `quote`, `problem`, and `severity`, when the rubric scores from issues. Empty otherwise, and for a human score. |

`rubric_id` is the category, the same three values as `target`. `dimension` is one of that category's names. The launch runs the probes after the checks, and the judge after the probes, for each target the fixture names. A pairwise result is stored beside the runs it cites, not as a dimension score. The pairwise pass is optional, and it is not part of the first surface.

## Cost and latency

Usage is read from the cited model-call records, not from a second meter. The logging view's token rule is the rule here: prefer the assistant message's `usage_metadata`, and fall back to the provider usage field. Input, output, reasoning, and total are kept when present. A cached-input count is kept when that metadata separates it.

The breakdown has one row per step, which is the call's `node_id`, plus a total. The arc chat has one step, `chat`. A narrative run's step is `narrative`. A scene run has one row per node, and every rewrite call sums into `scene_rewrite`. Each attempt is its own call, including a retry and a call that ended in error. A row holds the call count, the token sums, the summed `duration_ms`, and the estimated cost. The total row is the writer run's cost. Probe calls and judge calls are not steps of that total. Their cost is read from their own cited calls and shown on its own line. There is no budget, and a cost does not fail a run.

The run's own `duration_ms` is the wall clock from start to finish. It includes tool time and the gaps between turns. The breakdown's durations are model time only. Both are stored.

The stored usage is a reading of the cited records. A comparison may recompute the tokens and the durations from those records. If the two disagree, the records win. Cost cannot be recomputed from the records alone, because a call record has no price. The price snapshot is the authority for the estimate: one entry per model id that appeared, with USD per million input tokens, per million output tokens, an optional cached-input price, and the date the runner took the numbers. Where the runner reads the price is the runner's choice. The snapshot is what the run used.

Cached input uses the cached price when the snapshot has one. Otherwise those tokens are priced as input, and the cached count is still on the row. Reasoning tokens that are already inside the output count are not priced again. A model with no snapshot entry leaves estimated cost empty. Tokens and latency are still stored.

That is the comparison across providers. Money is this estimate. Token counts stay the provider's counts. Two models are compared on those figures.

A call still `running`, or a call with no usage, counts in the call count. Its missing token and duration fields are skipped, not stored as zero.

Optional exploration, once it exists, is another step in this breakdown. A run that explored and a run that did not are comparable, and the extra cost sits on that step. The arc chat has no such step.

## Comparison

A comparison is two or more runs with the same `fixture_id` and the same `fixture_version`. The view lines up the workflow version, the base-prompt hash, the resolved model and sampling, the prefix hash, the status, the comment, the base commit, the bible copies, the checks, the probes, the tool summary, the scores, and the usage, including the total cost and the cost of each step, and the probe and judge cost on their own lines.

A check lines up with another by name and `after_message`. A probe lines up with another by name, `after_message`, and model. When two probe models disagree, the view shows both. It does not pick one. A score lines up with another only when the target, the subject, the dimension, the rubric version, and the judge model match. A missing score is unscored. It is not a zero. The view shows the dimension scores and their notes, and, when one run was judged by more than one model, the median and the min–max range of those scores. The median is a reading of the rows. It is not a new record, and it is not a winner. A range wider than 1 is a spread to read. The view does not collapse the scores into one number. A small gap on the 1–5 scale is a reason to read the notes, not a result by itself.

Several runs of the same version and the same model are how variance shows. A median across them is a view over these records, not a new record.

A higher score on one fixture is evidence about that fixture. It is evidence about the workflow only when the same change is run on the fixture set.

The cited model calls are where the prompt and the response are read, including the prefix and the base prompt, and where the tool calls the model requested are read. The tool records are where the checks read what the tool returned.

## Export

The export is a JSON file of one run's stored result. It holds the fixture id and version, the workflow and version, the model binding, the status, the comment, the base commit, the timestamps, the checks, the probes, the scores with their notes, the tool summary, and the usage. The usage is the writer usage, the probe usage, and the judge usage.

The file does not hold the bible copies or the fixture message text. Those stay on the run and on the comparison. Prompts stay in the call log. The export is not a second copy of them.

## History

History is a reading of the stored runs. It is not a new aggregate table. For each finished run the series carries the finish time, the fixture, the checks that passed and the checks in total, the duration, the estimated cost, and each judge dimension as the median across the judge models on that run.

That median is the one the comparison computes when it lines a run up. It is not stored. One judge's score is that median. A dimension no judge scored is absent from the point. A missing score is a gap, not a zero.

A chart is one dimension: the target, the subject, and the dimension name. The rubric version stays on the score row and on the history point. It does not open another chart. A run judged under an older rubric and a run judged under a newer one are points on the same series.

The estimated cost is the writer total. When the run could not price it, the cost is empty, as [Cost and latency](#cost-and-latency) says, and an empty cost is not a zero.

A finished run is one whose status has left `running`. An unscored run is still finished. A run that is still `running` is not a point. An optional fixture filter limits the series to that fixture.

## Where a run is stored

Fixtures, sets, batches, and runs are rows in the application database: `data/app.sqlite` locally, Postgres on Railway, in the place the persistence doc reserved. They are scoped by `user_id`. They are not part of a story, and they are not in a story export. The bible copies are the story document, the same JSON the story row holds. An evaluation has no blob, and it does not use the bucket. Prompts stay in the call log.

| Operation | Role |
| --- | --- |
| `put_fixture`, `get_fixture`, `list_fixtures` | A new fixture, or a new version of one. An existing version is not overwritten. |
| `create_set`, `rename_set`, `delete_set`, `list_sets` | A named list. Delete drops the set and its membership, not the fixtures or the runs. |
| `add_member`, `remove_member` | Membership is the fixture id and its position. Removing a member leaves the fixture. |
| `start_run` | Insert `running`, with the fixture copy, the version, the binding, `bible_before`, the `workflow_run_id`, and the comment, base commit, and batch id when the launch set them. |
| `start_batch` | Insert the batch with the ordered fixture ids, the shared comment and base commit, the set id when the launch was a set, and the configs. |
| `advance_batch` | Record how far the batch got. The next fixture starts only after the current run ends `success` or `error`. A stop, a `cancelled` run, or an interrupted batch does not start the rest. |
| `finish_run` | Status, `bible_after`, `workflow_call_ids`, usage, the price snapshot, the tool summary, and the checks. |
| `add_probes` | The probe results. Their call ids join the cited set. |
| `add_score` | Append a score. Judge call ids join the cited set. |
| `add_pair` | Store an optional pairwise result that cites two runs. Its judge call ids join the cited set. The first surface does not call it. |
| `get_run`, `list_runs` | Newest first. Filters include the fixture, the workflow version, and the model. |
| `cited_call_ids` | The union of `workflow_call_ids`, probe `call_ids`, score `judge_call_ids`, and pairwise judge call ids. With a user id, that user's runs. With none, every run, which is what the retention routine reads. |

The persistence doc's deletion routine asks `cited_call_ids` and excludes those records. This doc does not add a second retention rule. Deleting a run drops its citations. A call another run still cites stays. Deleting the story or the thread does not delete the run.

The runner writes this record itself. A library may replace that runner only if it stores this same record and still cites the call log. The architecture does not depend on one.

## The first surface

The user launches a fixture against a workflow version and a model config, then reads the comparison. That launch runs the workflow, the checks, the probes the fixture asked for, and the judge targets it named. The launch may name a writer config, and on a scene run an outline, critique, and rewrite config, a list of judge configs, and a list of probe configs, and it may send a comment and a base commit. An omitted config uses that node's registry default. Naming a config does not change the saved selection. A chat or narrative launch that names an outline, critique, or rewrite config is refused. A single-fixture launch is not a batch.

The command `eval run` names a fixture. It may repeat `--config` for another writer config, and it may pass `--outline-config`, `--critique-config`, `--rewrite-config`, `--judge-config`, `--probe-config`, `--comment`, and `--base-commit`. An omitted config uses that node's registry default. `--app-dir`, when set, reads the API key and the config document from that directory and does not write them. Fixtures, stories, runs, the call log, and checkpoints stay in the data directory from the environment. The default a run uses is the registry role as stored in that config document, so an edited writing role still counts as the default, and a Settings selection of some other config does not. `eval import --from <scratch> --into <app data dir>` copies finished runs, `success`, `error`, and `cancelled`, and skips `running`. The user id becomes the local user. An eval id already in the destination is skipped. Stories, sets, and batches are not copied. A fixture version a copied run names is inserted when that fixture id and version are not already there, at that version. The model calls those runs cite, and the tool calls whose parent is one of those calls, are copied with the same ids. The command prints how many runs were copied and how many were already there.

The user can also keep named sets of fixtures, launch a set or every fixture as one batch, export one run's result, and read the history of finished runs. That user is the owner of the set, the batch, and the run. There is no separate admin role. The launch, the batch, the export, the history, and the comparison are endpoints of the API in [application.md](application.md), and the screen is in the frontend that doc describes. This doc says what the surface does, and not how the screen is laid out.

Evaluations do not run in CI.

## What stays open

The judge rubric, the scale, and the suite are the ones in this doc.
