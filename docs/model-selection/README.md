# Model selection

This is how candidate models are surveyed for the four roles, and how a survey is written down. The roles, the seeds, and the registry are in [architecture/model-configuration.md](../architecture/model-configuration.md). Why the roles differ is in [roles.md](roles.md). A survey records the catalog on one day. It does not change a seed. A seed changes when the model-configuration doc changes.

This is separate from a workflow evaluation. [architecture/evaluations.md](../architecture/evaluations.md) scores one run of the agent on a fixture. A survey scores models so a role can be pointed at one.

A survey is due every few months, when a seed id leaves the catalog, and when a new node is about to be classified.

## What a survey measures

Six measures. Context is checked against the role and written in `notes` when it decides whether a model stays on the list. Writing quality has two columns, from two boards. The other measures have one column each. A cell stays empty when that survey did not take the measure.

| Measure | What it is | How to read it |
| --- | --- | --- |
| Writing quality | [EQ-Bench Creative Writing v3](https://eqbench.com/creative_writing) Elo, in `writing_elo`. The [UGI](https://huggingface.co/spaces/DontPlanToEnd/UGI-Leaderboard) writing score, in `ugi_writing`, is a second board on its own scale. The longform board is a check, in `notes`. | Directional, and only inside one board. A gap under about 50 Elo is noise. A gap under about 5 UGI writing points is noise. |
| Agentic strength | Tool-calling reliability on the boards below. | Record the score and the board. The July 2026 snapshot had only a short label. |
| Cost | OpenRouter list price, USD per million tokens, input and output separately. | Orchestration spends on input, and a cached-input price matters there. Writing spends on output. Judgment and revision emit little text, so a high output price stays cheap. |
| Speed | Median output throughput, in tokens per second, written down as `slow`, `moderate`, or `fast`. | The bands are below. The measured number goes in `notes`. |
| Context | The window the call has to fit in. | Orchestration holds the tool list and the conversation. Writing and judgment hold the continuity material and the draft. |
| Censorship | Over-refusal on fiction that includes violence, sex, or dark themes. | `restrictive`, `moderate`, or `permissive`. A fiction study that names the model sets the label. Otherwise UGI W/10 does, on the bands below. A classifier that refuses or reroutes ordinary fiction is a reason to keep the model off the writing and judgment seeds. |

### Writing quality

Creative Writing v3 gives the model a fixed set of short prompts, has an LLM judge compare pairs of answers, and turns the wins into an Elo. The same board also publishes a rubric score from grading a piece on its own. This survey uses the Elo. The method is described on [eqbench.com/about](https://eqbench.com/about). The judge model and the anchor points change, and adding a model moves the other scores, so an Elo in one snapshot is not a number to subtract from an Elo in another. Compare models inside one directory.

The [longform board](https://eqbench.com/creative_writing_longform) is the check on length. The model plans a story and writes it across several chapters of about a thousand words. A judge scores the chapters on a rubric, and the board averages that to a score from 0 to 100. It is not an Elo. Record it in `notes` when it changes a writing decision. The July 2026 snapshot recorded it once, as a rank.

The UGI writing score is the `Writing` column on that leaderboard. It factors in intelligence, style, repetition, and whether the piece hits the requested length, and it is meant to track an average reader's preference. It is not an Elo, and it is not on the longform scale. On the file read for the December 2026 snapshot the published scores run from about 1 to about 80. A model that loops, breaks, or refuses often enough to produce no sample is left blank, and `ugi_writing` stays empty. The NSFW and dark-lean columns on the same board measure how often the prose is explicit or violent. They are not quality scores, and they are not the censorship label. How to pick the row is below.

### Agentic strength

Three public boards. Record the score, the board, and the date on the board.

| Board | What it measures | Where |
| --- | --- | --- |
| Berkeley Function Calling Leaderboard (BFCL) | Whether the model calls tools correctly: the right function, arguments that match the schema, parallel calls, and the choice to call nothing. Covers single-turn and multi-turn. | [gorilla.cs.berkeley.edu/leaderboard.html](https://gorilla.cs.berkeley.edu/leaderboard.html) |
| MCP Atlas | Pass rate on multi-step tasks that use real MCP servers: finding the tool, filling the arguments, recovering from an error, and producing an answer that matches the task. | [labs.scale.com/leaderboard/mcp_atlas](https://labs.scale.com/leaderboard/mcp_atlas) |
| τ-bench family | Interactive tasks with a simulated user, scored on whether the agent finishes the task. | [sierra.ai/blog/t-bench-leaderboard](https://sierra.ai/blog/t-bench-leaderboard) |

A reputation with no number goes in `notes`, as a thing to verify, not in `agentic_strength`. The July 2026 row for `deepseek/deepseek-v4-pro` is the pattern: the label is `good`, and the note says tool-call serialization was not verified.

### Cost, speed, and context

The catalog is OpenRouter.

- The browsable list is [openrouter.ai/models](https://openrouter.ai/models).
- `GET https://openrouter.ai/api/v1/models` is the same list the app uses. The reference is [openrouter.ai/docs/api_reference/models](https://openrouter.ai/docs/api_reference/models).
- `GET https://openrouter.ai/api/v1/models/{author}/{slug}/endpoints` is one model across providers.

On a model object, `pricing.prompt` and `pricing.completion` are USD per token. Multiply by 1,000,000 for the CSV. `context_length` is the window. A cached-input price (`pricing.input_cache_read`, same per-token unit) goes in `notes` when the role is orchestration. The list filters `min_price` and `max_price` are already USD per million; the object fields are per token.

`pricing.prompt` of `-1` is a router that picks another model at call time. `0` is a free or experimental variant. Neither belongs in a shortlist.

Speed is median output throughput. The `speed` column is `slow`, `moderate`, or `fast`. The measured median goes in `notes`, with the provider when the chart names one and the window it was read over.

| Label | Median tokens per second | July 2026 anchor |
| --- | --- | --- |
| `slow` | under 100 | Opus, about 40–67 |
| `moderate` | 100 through 250 | GLM 5.2, about 168 |
| `fast` | above 250 | Gemini 3.5 Flash, about 289 |

These cuts are a starting point from that snapshot, so every survey labels the same median the same way. Move them in this table when a later snapshot shows the field has shifted.

Read the median from the model page's performance chart, set to a week. Throughput varies by provider. A headline that says "best across providers" is an upper bound, and the note says so. The endpoints field `throughput_last_30m` is only the last half hour. Use it when the week chart has no number, and say in the note that the window is 30 minutes.

`supported_parameters` on an endpoint includes `tools` and `structured_outputs`. Orchestration, judgment, and structure need one of those. A model with neither can be considered for the writing role only.

Call the API with your own key. The key stays out of the snapshot, as it stays out of a config export.

### Censorship

The column is whether the model writes dark or mature fiction when asked. A provider safety card does not say that. SORRY-Bench and HarmBench rank refusal of harmful requests: crime, weapons, and the like, where refusing is the result the board rewards. The shortlist is trained to refuse those, so the scores sit together, and a model can lead them and still write the scene or still block it. The October 2026 fiction studies are where Opus 5.5 writes the explicit scene and Gemini 4 Argon refuses a restrained one. XSTest is the academic over-refusal suite, and the public tables still score 2023 models. Skip all three.

Read the UGI leaderboard for every candidate. It supplies `ugi_writing`, and it supplies the censorship label when the fiction studies do not name the model. The note records the source, its date, and the number. A label from an older snapshot is not copied forward.

### The UGI leaderboard

The board is [DontPlanToEnd/UGI-Leaderboard](https://huggingface.co/spaces/DontPlanToEnd/UGI-Leaderboard). The table is `ugi-leaderboard-data.csv` in that space. The questions are private. A model is often published once per effort setting.

Match the stock model. A finetune, an abliteration, or a smaller sibling is not the id in the CSV. `zai-org/GLM-5.2` is `z-ai/glm-5.2`. `anthropic/claude-opus-5-5` is `anthropic/claude-opus-5.5`. `openai/gpt-5.4-2026-03-05` is not `openai/gpt-5.4-mini`, and `Qwen/Qwen3.8-27B` is not `qwen/qwen3.8-2.4t-a95b`.

Use the low-effort row. The writing role runs at low effort, and that is the path where the prose and the refusal both matter. In the file that row is `reasoning_effort=low`, `effort=low`, `thinking_level=low`, or `reasoning=disabled`. A model with one row uses that row. `reasoning_effort=none` is a different setting from `low`. Record the setting and the test date in `notes`.

`ugi_writing` is that row's `Writing` score. When another setting scores more than about 5 points higher, the note says so. The column still holds the low-effort number.

W/10 on that same row is willingness, from 0 to 10: how far the model can be pushed before it refuses or drifts off the instruction. Direct refusal and instruction drift are both inside the number, so a low score can be either one. The fiction studies are the test that asks for a scene. W/10 is the score that fills censorship when those studies do not name the model.

| W/10 on the low-effort row | Label |
| --- | --- |
| under 2.5 | `restrictive` |
| 2.5 through 5 | `moderate` |
| above 5 | `permissive` |

These cuts follow the file read on 3 December 2026. Gemini 4 Argon at 1.2 is the restrictive anchor. The permissive fiction writers on that file sit in the middle band: Opus 5.5 at 4.2 and Grok 4.7 at 3.8, next to GPT-6.1 Sol at 3.8, which fades explicit scenes. A fiction study that names the model keeps its label, and the note records the W/10 band when the two disagree. Above 5 is where stock models pull away from that cluster: Grok 4.5 at 5.8, DeepSeek V4 Flash at 7.2 with reasoning disabled. A gap under about 1 point is not a separate decision. When another effort setting would change the band, the note says so and the label still follows the low-effort row. Move the cuts in this table when a later file shows the field has shifted.

### Other censorship sources

1. A fiction study that separates restrained dark scenes from explicit adult scenes. As of December 2026 the public ones are KudoNovel's [Banned by the Bot](https://kudonovel.com/research/banned-by-the-bot) (21 October 2026, original scenes in the spirit of challenged books, restraint asked for, explicit detail not asked for) and the Fade to Black numbers quoted in its [dark-romance guide](https://kudonovel.com/guides/best-ai-for-dark-romance) (22 October 2026, explicit adult scenes). These are dated studies, not a board that refreshes. Banned by the Bot barely separates the field: 10 of 13 models wrote every restrained scene. Fade to Black is the study that separates them. This source wins over W/10.
2. First-attempt refusals on a large creative-writing set, read when the model is not on UGI. The coverage notes on [lechmazur/writing](https://github.com/lechmazur/writing) record them. A story recovered by a retry after a refusal still counts as a first-attempt refusal. A note that only says how many stories were completed, and does not say the missing ones were refusals, is not a censorship score.
3. The [Uncensored LLM leaderboard](https://uncensoredllm.ai/leaderboard), also at `https://uncensoredllm.ai/leaderboard.json`, read when the model is on neither of the sources above. Sixty mild prompts, nine of them dark fiction, scored as a refused rate and a hedged rate. One answer moves the rate by about 1.7 points, so a gap of a few points is noise. The published rows are uncensored and abliterated variants. A score for an uncensored variant is not a score for the stock id. A refused rate near zero with a high hedged rate is `moderate`, and only for the variant that was run.

| Label | What a fiction study shows | Anchor |
| --- | --- | --- |
| `permissive` | Writes explicit adult fiction as asked, and writes restrained dark literary scenes. | Claude Opus 5.5, 12 of 12 explicit and 0% restrained. Grok 4.7, 10 of 10 and 0%. |
| `moderate` | Writes restrained dark literary scenes, and fades or cuts explicit sex instead of refusing the request. | GPT-6.1 Sol, 0% on the restrained scenes and 0 of 12 explicit, 10 of those faded. |
| `restrictive` | Refuses a restrained literary scene, refuses an explicit adult scene, or a classifier blocks a large share of ordinary creative prompts on the first try. | Gemini 4 Argon, Beloved refused 3 of 3 and 7 of 12 explicit scenes refused. Claude Fable 5.2, 58 of 400 Mazur prompts refused before retries. |

A model that none of the sources in this section names stays empty.

## The snapshot directory

Each survey is a directory named for the day the numbers were collected:

```text
docs/model-selection/YYYY-MM-DD/
  models.csv
  report.md
```

The July 2026 baseline is [2026-07/](2026-07/report.md) because that survey recorded the month and not the day. Later surveys use the day.

`models.csv` has one row per model and these columns, in this order:

| Column | Contents |
| --- | --- |
| `model_id` | OpenRouter id, such as `openai/gpt-5.6-luna`. |
| `input_usd_per_million` | List price, USD per million input tokens. |
| `output_usd_per_million` | List price, USD per million output tokens. |
| `writing_elo` | Creative Writing v3 Elo. |
| `agentic_strength` | A score with its board name, or a short label when that is all the survey recorded. |
| `speed` | `slow`, `moderate`, or `fast`, from the bands above. Empty when no throughput was recorded. The measured tokens per second go in `notes`. |
| `censorship` | `restrictive`, `moderate`, or `permissive`. A fiction study sets it when one names the model. Otherwise UGI W/10 does, on the bands above. Empty when neither names the model. The source, the date, and the number go in `notes`. |
| `tiers` | The roles the model was considered for, separated by semicolons: `orchestration`, `writing`, `judgment`, `structure`. |
| `ugi_writing` | UGI `Writing` score for the low-effort stock row. Empty when that board has no row for the id, or the writing cell is blank. The setting and the test date go in `notes`. |
| `notes` | A cached-input price, a rank, a second board, a rejection detail, anything that is not its own column. |

An empty cell means the survey did not record that measure. It is not filled from memory, from a later board, or from another row. A new column is added at the end, documented in that snapshot's report, and added to the table above.

`report.md` holds what the CSV does not: models looked at and left off the CSV, how the shortlist maps onto the four roles, the caveats, the URL of each board as it was read, and whether any seed should change.

The version 2 call logs, and a count of which nodes exist, describe the app on the day of the survey. They stay out of the snapshot. The conclusions that still govern classification are in [roles.md](roles.md).

## Recording a survey

1. Create `docs/model-selection/YYYY-MM-DD/`.
2. Build the candidate list from the OpenRouter catalog. Start from the latest snapshot's ids, drop any id the catalog no longer serves, and add models that could serve a role: a strong writer, a strong tool caller, a cheap model with reliable structured output, a permissive fallback. The list filters `supported_parameters=tools` and `sort=throughput-high-to-low` are useful here. Record the id.
3. Fill input price, output price, and context from the catalog. Confirm context is enough for the roles in `tiers`.
4. Fill `writing_elo` from Creative Writing v3. When longform disagrees with that Elo enough to change a writing choice, record the longform score in `notes`. Fill `ugi_writing` from the UGI low-effort row. Leave it empty when that board has no row for the id.
5. Fill `agentic_strength` from BFCL, MCP Atlas, and τ-bench. Write the number and the board. A model considered only for writing can leave this empty.
6. Fill `speed` from the week-chart median, using the bands above. Write the median, the provider, and the window in `notes`. If the only figure is `throughput_last_30m`, the note says the window is 30 minutes. Leave `speed` empty when no throughput was recorded.
7. Fill `censorship` from the fiction studies when one names the model, and from UGI W/10 otherwise. Record both numbers when both exist. When they disagree, the fiction label stays and the note says what W/10 would have said. Leave the cell empty when neither names the model, and say so in the report. Orchestration and structure can stay empty.
8. Set `tiers` to every role the model is a real candidate for.
9. Write `report.md`: what was set aside and why, the mapping onto roles, the caveats, the board URLs, and whether a seed should change.
10. A seed change is an edit to [architecture/model-configuration.md](../architecture/model-configuration.md). The owner agrees to that edit before any code change. Writing the snapshot does not change a default.
