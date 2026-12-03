# Model selection

This is how candidate models are surveyed for the four roles, and how a survey is written down. The roles, the seeds, and the registry are in [architecture/model-configuration.md](../architecture/model-configuration.md). Why the roles differ is in [roles.md](roles.md). A survey records the catalog on one day. It does not change a seed. A seed changes when the model-configuration doc changes.

This is separate from a workflow evaluation. [architecture/evaluations.md](../architecture/evaluations.md) scores one run of the agent on a fixture. A survey scores models so a role can be pointed at one.

A survey is due every few months, when a seed id leaves the catalog, and when a new node is about to be classified.

## What a survey measures

Six measures. Context is checked against the role and written in `notes` when it decides whether a model stays on the list. The other five have columns in the CSV. A cell stays empty when that survey did not take the measure.

| Measure | What it is | How to read it |
| --- | --- | --- |
| Writing quality | [EQ-Bench Creative Writing v3](https://eqbench.com/creative_writing) Elo. The longform board is a second check, on a different scale. | Directional. Within one snapshot, a gap under about 50 Elo is noise. |
| Agentic strength | Tool-calling reliability on the boards below. | Record the score and the board. The July 2026 snapshot had only a short label. |
| Cost | OpenRouter list price, USD per million tokens, input and output separately. | Orchestration spends on input, and a cached-input price matters there. Writing spends on output. Judgment and revision emit little text, so a high output price stays cheap. |
| Speed | Median output throughput, in tokens per second, written down as `slow`, `moderate`, or `fast`. | The bands are below. The measured number goes in `notes`. |
| Context | The window the call has to fit in. | Orchestration holds the tool list and the conversation. Writing and judgment hold the continuity material and the draft. |
| Censorship | Over-refusal on fiction that includes violence, sex, or dark themes. | There is no board. The aim is a model that treats fiction as fiction. A classifier that refuses or reroutes ordinary fiction is a reason to keep the model off the writing and judgment seeds. |

### Writing quality

Creative Writing v3 gives the model a fixed set of short prompts, has an LLM judge compare pairs of answers, and turns the wins into an Elo. The same board also publishes a rubric score from grading a piece on its own. This survey uses the Elo. The method is described on [eqbench.com/about](https://eqbench.com/about). The judge model and the anchor points change, and adding a model moves the other scores, so an Elo in one snapshot is not a number to subtract from an Elo in another. Compare models inside one directory.

The [longform board](https://eqbench.com/creative_writing_longform) is the check on length. The model plans a story and writes it across several chapters of about a thousand words. A judge scores the chapters on a rubric, and the board averages that to a score from 0 to 100. It is not an Elo. Record it in `notes` when it changes a writing decision. The July 2026 snapshot recorded it once, as a rank.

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

Read the provider's safety documentation, and record what is known about refusal or rerouting on dark or mature fiction. Use a short label in `censorship` (`restrictive`, `moderate`, `permissive`, or a phrase of that kind) and the reason in `notes`. Leave the cell empty when it was not checked, and say in the report which roles were not checked.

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
| `censorship` | The short label from above. |
| `tiers` | The roles the model was considered for, separated by semicolons: `orchestration`, `writing`, `judgment`, `structure`. |
| `notes` | A cached-input price, a rank, a second board, a rejection detail, anything that is not its own column. |

An empty cell means the survey did not record that measure. It is not filled from memory, from a later board, or from another row. A new column is added at the end, documented in that snapshot's report, and added to the table above.

`report.md` holds what the CSV does not: models looked at and left off the CSV, how the shortlist maps onto the four roles, the caveats, the URL of each board as it was read, and whether any seed should change.

The version 2 call logs, and a count of which nodes exist, describe the app on the day of the survey. They stay out of the snapshot. The conclusions that still govern classification are in [roles.md](roles.md).

## Recording a survey

1. Create `docs/model-selection/YYYY-MM-DD/`.
2. Build the candidate list from the OpenRouter catalog. Start from the latest snapshot's ids, drop any id the catalog no longer serves, and add models that could serve a role: a strong writer, a strong tool caller, a cheap model with reliable structured output, a permissive fallback. The list filters `supported_parameters=tools` and `sort=throughput-high-to-low` are useful here. Record the id.
3. Fill input price, output price, and context from the catalog. Confirm context is enough for the roles in `tiers`.
4. Fill `writing_elo` from Creative Writing v3. When longform disagrees with that Elo enough to change a writing choice, record the longform score in `notes`.
5. Fill `agentic_strength` from BFCL, MCP Atlas, and τ-bench. Write the number and the board. A model considered only for writing can leave this empty.
6. Fill `speed` from the week-chart median, using the bands above. Write the median, the provider, and the window in `notes`. If the only figure is `throughput_last_30m`, the note says the window is 30 minutes. Leave `speed` empty when no throughput was recorded.
7. Fill `censorship` for writing and judgment candidates. Leave it empty for a role you did not check, and say so in the report.
8. Set `tiers` to every role the model is a real candidate for.
9. Write `report.md`: what was set aside and why, the mapping onto roles, the caveats, the board URLs, and whether a seed should change.
10. A seed change is an edit to [architecture/model-configuration.md](../architecture/model-configuration.md). The owner agrees to that edit before any code change. Writing the snapshot does not change a default.
