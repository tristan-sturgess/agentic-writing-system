# July 2026 model survey

Baseline snapshot. The day was not recorded, so the directory is the month. Prices are OpenRouter list prices, USD per million tokens. `writing_elo` is EQ-Bench Creative Writing v3. Agentic strength is the qualitative label this survey wrote down; the raw board scores were not kept. `speed` is the band in [the survey README](../README.md), applied where this survey recorded a tokens-per-second figure. Those figures were best-provider numbers, and the provider was not named. The rows are in [models.csv](models.csv).

The model ids in the balanced bundle below are the seeds in [architecture/model-configuration.md](../../architecture/model-configuration.md). Effort values live in that doc. This file is the survey those seeds were chosen from. It is not a current recommendation. The boards move, and a later directory supersedes these numbers. A later snapshot does not change a seed.

`ugi_writing` was added to the CSV schema with the December survey. This snapshot did not read that board, so the cells are empty.

## How the numbers were read

- A gap under about 50 Elo was treated as noise. The creative-writing board is LLM-judged and was described as reshuffling monthly.
- Throughput on OpenRouter varies by provider. The tok/s figures are best-provider numbers. Where one was recorded, `speed` is the README band and the figure is in the notes: about 40, about 40–67, and about 62 are `slow`, about 168 is `moderate`, and about 289 is `fast`. Several rows were only called moderate or fast, with no figure. Sonnet is among them. Those cells are empty, and the original word is in the notes.
- Structured output needs tool support. The candidates in the CSV were recorded as having it.
- `google/gemini-3.5-flash` is the one row with a cached-input price: $0.15 per million tokens, against $1.50 uncached. That discount is the reason it was the budget orchestration candidate.

## Left off the CSV

Community fiction fine-tunes, including TheDrummer's Cydonia and Skyfall, are permissive and cheap. They had no tool support, small contexts, and weak long-form coherence. They were set aside for every role that calls a tool. A tool-free drafting step could look at one, and coherence is the objection there too. No specific id, price, or score was recorded, so they have no rows.

A nano model at $0.20 input and $1.25 output per million was mentioned for summary only, next to `openai/gpt-5.4-mini`. The id was not recorded, so it has no row.

## Bundles

Three bundles. Writing taste is personal, and refusal tolerance depends on the story. The balanced column is the one the seeds were taken from. The other two were alternatives.

| Role | Balanced | Quality-max | Budget / permissive |
| --- | --- | --- | --- |
| `orchestration` | `anthropic/claude-sonnet-5` | `anthropic/claude-sonnet-5` | `google/gemini-3.5-flash` |
| `structure` | `google/gemini-3.5-flash-lite` | `openai/gpt-5.4-mini` | `deepseek/deepseek-v4-flash` |
| `judgment` | `anthropic/claude-sonnet-5` at medium effort | `google/gemini-3.1-pro-preview` at high effort | `z-ai/glm-5.2` at medium effort |
| `writing` | `openai/gpt-5.6-luna` | `openai/gpt-5.6-sol` or `anthropic/claude-opus-4.7` | `z-ai/glm-5.2` or `x-ai/grok-4.5` |

Revision used the judgment model in every bundle: sonnet-5, opus-4.7, and glm-5.2. It was kept off the writing model so the writing role could be a weak tool caller.

Judgment had no table of its own. The survey used the writing and orchestration shortlists at capped effort, and ruled out a small model for this role at any price. The ones it named were sonnet-5, `google/gemini-3.1-pro-preview` ($2 / $12, strong long-context judgment), and `openai/gpt-5.6-terra` when staying in the GPT family.

`anthropic/claude-fable-5` led the longform board and placed second on Creative Writing v3 (2156). It costs more than Opus ($10 / $50) and was the most restrictive model in the writing tier: a safety classifier that can refuse or reroute, with reports of friction on ordinary fiction. The survey left it off the seeds and marked it as a one-scene trial for a story that runs dark.

`z-ai/glm-5.2` is only in the writing tier of the CSV. The budget bundle also puts it on judgment and on revision. It was described as a better writer than a tool agent, which is why the balanced bundle left it on writing alone.

## What stayed out

The survey was written against version 2's call logs and against a scene graph of nine nodes. Those counts described that build. They are not repeated here. The conclusions that still govern a new node are in [roles.md](../roles.md).
