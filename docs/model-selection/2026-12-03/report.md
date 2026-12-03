# 3 December 2026 model survey

Numbers collected on 3 December 2026. Prices are OpenRouter list prices, USD per million tokens, from `GET https://openrouter.ai/api/v1/models` that day. Every July 2026 id is still in the catalog. The rows are in [models.csv](models.csv).

This file does not change a seed. The seeds stay the July choices in [architecture/model-configuration.md](../../architecture/model-configuration.md) until that doc changes. Elo is not comparable to the July snapshot: the board moves when models are added.

## How the numbers were read

- `writing_elo` is EQ-Bench Creative Writing v3, one decimal, from `creative_writing.js?v=1.0.91` on [eqbench.com/creative_writing.html](https://eqbench.com/creative_writing.html). A gap under about 50 Elo is noise inside this snapshot. Two names on that file are prefixed with `*`: `kimi-k3.1-pro` and `gemini-4-argon`. The page fetched this day does not say what the mark means, so the notes record the prefix and nothing more.
- `ugi_writing` is the UGI `Writing` score at the low-effort stock row, from `ugi-leaderboard-data.csv` in [DontPlanToEnd/UGI-Leaderboard](https://huggingface.co/spaces/DontPlanToEnd/UGI-Leaderboard), fetched this day. The newest test date in the file is 27 November 2026. The setting and the test date are in `notes`. A gap under about 5 points is noise. The row rule is in [the survey README](../README.md). Twenty-three ids matched. No row was copied from a sibling: Opus 5, Kimi K3, Kimi K3.1 Pro, GLM 5.3, Sonnet 5.5, the Qwen flash ids, and GPT-5.4 mini are among the ids left blank. Argon at low thinking is 79.71, the top score in the file. Luna, the writing seed, is 46.97 at `reasoning_effort=low`.
- Longform scores are the 0–100 rubric on [eqbench.com/creative_writing_longform.html](https://eqbench.com/creative_writing_longform.html), from `creative_writing_longform.js?v=1.0.9`. A score is in `notes` where it changes a writing or judgment choice. The short-form leader is not the longform leader.
- `agentic_strength` is the pass rate on the comparison chart at [labs.scale.com/leaderboard/mcp_atlas](https://labs.scale.com/leaderboard/mcp_atlas), read in the browser on this day. The chart row's effort suffix, when it has one, is in `notes`. Berkeley Function Calling Leaderboard V4 at [gorilla.cs.berkeley.edu/leaderboard.html](https://gorilla.cs.berkeley.edu/leaderboard.html) still says last updated 12 April 2026 and was not used. No public τ-bench score table covering this shortlist was found, so τ-bench was not used.
- `speed` is the band in [the survey README](../README.md). The number in each note is the model page's 1-week chart, P50, "best across providers." That headline is an upper bound, and the provider is not named. The page default was already 1 week.
- Every id in the CSV advertises `tools` and `structured_outputs` on the catalog object. Context is about 1M tokens except where a note says otherwise. A cached-input price is in the note.
- `censorship` uses the bands in [the survey README](../README.md). Provider cards do not describe fiction refusal, and July's labels were not copied forward. A KudoNovel study that names the model sets the label: Banned by the Bot (21 Oct, restrained scenes) and Fade to Black (22 Oct, explicit adult scenes). Claude Opus 5.5, Grok 4.7, and Claude Sonnet 5.5 are `permissive`. Gemini 4 Argon is `restrictive`. UGI W/10 fills the rest, from the same low-effort row as `ugi_writing`. Opus 5.5 at W/10 4.2 and Grok 4.7 at 3.8 would have been `moderate` from that band; the fiction studies keep them `permissive`. Argon's W/10 1.2 agrees with `restrictive`. Where no fiction study names the model, W/10 under 2.5 is `restrictive`, 2.5 through 5 is `moderate`, and above 5 is `permissive`. Kimi K3 and DeepSeek V4.1 Flash wrote every restrained scene, were not in the explicit study, and have no UGI row, so those cells stay empty. Mazur's coverage notes name Claude Opus 4.7 and Claude Fable 5 without calling the gaps refusals; UGI is what labels them `restrictive`. The Uncensored LLM leaderboard publishes uncensored variants, which are not these ids.

## Left off the CSV

These ids are in the catalog and are not on Creative Writing v3 or on the MCP Atlas chart read this day. They have no row. A scored sibling at the same or a lower price is the one to use until a later survey scores them.

| Id | List price, input / output | In the catalog |
| --- | --- | --- |
| `openai/gpt-6.2-sol` | $2 / $10 | 17 November 2026. Same price as scored `openai/gpt-6-sol`. |
| `openai/gpt-6.2-astra` | $8 / $40 | 17 November 2026. |
| `anthropic/claude-fable-5.2` | $8 / $40 | 9 November 2026. Cheaper than scored `anthropic/claude-fable-5.1`. |
| `google/gemini-4-neon` | $3 / $15 | 18 November 2026. |
| `google/gemini-4-hydrogen` | $1.50 / $7.50 | 12 November 2026. |
| `google/gemini-4-carbon` | $4 / $20 | 10 November 2026. Same price as scored `google/gemini-4-argon`. |
| `z-ai/glm-5.4` | $1.40 / $4.40 | 2 December 2026. |
| `minimax/minimax-m4` | $0.80 / $3.10 | 3 December 2026. |

`:batch` and `:pro` variants were skipped. Routers and free variants were skipped.

## What the boards disagree on

Creative Writing v3 rank 1 is `openai/gpt-6-astra` at 2176.9. Longform rank 1 is `anthropic/claude-opus-5` at 86.3. Astra's longform score is 82.8, tied with `openai/gpt-6-sol`, which costs $2 / $10 against Astra's $10 / $50. Astra is also `slow` (72 tok/s). For a drafting role, Sol is the GPT choice, and Opus 5 is the one the longform board actually leads.

`moonshotai/kimi-k3.1-pro` is 2172.6 on the short board, inside the noise of Astra, with the `*` prefix. Its output price is $8.80 and its longform score is 79.9, behind Sol, Grok 4.7, and GLM 5.3. It is not the writing value on this snapshot.

`z-ai/glm-5.3` is 2076.4 and longform 81.8, at $1.40 output, `moderate` at 218 tok/s. The current writing seed, `openai/gpt-5.6-luna`, is 1831.5 and longform 75.5, at $1.20 output. The Elo gap is about 245, well past the noise band, at almost the same output price. The catalog lists GLM 5.3 input at $0.0697 per million. That figure is so far from every other flagship here that it should be confirmed before anyone treats it as the orchestration price. The writing case uses the output price, which sits in a normal range.

`google/gemini-4-argon` leads MCP Atlas at 90.7% and is only 1757.8 on the short writing board, again with a `*` prefix. Longform is 80.9. UGI writing reverses that short board: Argon at low thinking is 79.71, the top score in the file. It is an orchestration and judgment candidate, and a weak draft model on the short board for the price. It is `slow` (47 tok/s). It is also `restrictive`: the October studies are the one place it refuses fiction that the other frontier models write, including a restrained scene from Beloved, and UGI W/10 is 1.2. That is a reason to keep it off a writing seed, and off judging a dark scene. The UGI writing lead does not overcome that. It does not by itself move the orchestration seed.

`x-ai/grok-4.7` is the other split. It is `permissive` on the October studies and only 54.14 on UGI writing, so the willingness does not make it the prose pick. Opus 5, the longform leader, has no UGI row. Opus 5.5, the scored sibling, is 70.01 and stays `permissive` because of the fiction studies, not because of its W/10 of 4.2.

## Bundles

Three bundles, as in the July survey. They are candidates. They are not seeds.

| Role | Balanced | Quality-max | Budget |
| --- | --- | --- | --- |
| `orchestration` | `google/gemini-3.5-flash` | `google/gemini-4-argon` | `moonshotai/kimi-k3` |
| `structure` | `deepseek/deepseek-v4.1-flash` | `google/gemini-3.8-flash` | `deepseek/deepseek-v4-flash` |
| `judgment` | `anthropic/claude-opus-5` | `anthropic/claude-opus-5` | `z-ai/glm-5.3` |
| `writing` | `z-ai/glm-5.3` | `anthropic/claude-opus-5` | `z-ai/glm-5.3` |

Orchestration stays on Gemini 3.5 Flash in the balanced column. It is 83.6% on MCP Atlas, `moderate` at 168 tok/s, and the cached input is still $0.15 per million against $1.50 uncached. Argon is 7 points higher on that chart and about three times slower. Kimi K3 is the budget column: 82.3% on MCP Atlas (max), input $0.19, cached input $0.18, `moderate` at 151 tok/s. Its output price is $16, which matters for writing and does not matter much for orchestration. Qwen3.8 2.4T is 84.5% (xhigh) at $2 input, in the same price band as Sonnet, with no cache discount like Flash's. GLM 5.3's 84.2% would undercut this column if the $0.0697 input price is real. It is not the balanced pick until that price is confirmed. The current seed, Sonnet 5, is `slow` (97 tok/s) and is not on the MCP Atlas chart. Sonnet 5.5 is the same list price, `moderate` at 116 tok/s, cached input $0.10, and also absent from both boards, so it does not replace the seed on this survey.

Structure's balanced pick is DeepSeek V4.1 Flash: Elo 1539.9, close to the seed's 1559.3, `fast` at 265 tok/s, $0.05 / $0.48 against the seed's $0.30 / $2.50. Gemini 3.8 Flash is the quality-max column at Elo 1744.4 and $0.825 / $4.125, still a structured-output model. There is no schema benchmark behind that column, only the higher writing Elo. DeepSeek V4 Flash is the budget column at $0.09 / $0.18, with a weaker longform score (66.0 against 74.0). GPT-6 Luna and Haiku 5.5 are $0.10 / $0.50 with structured output and no writing score, so they stay in the CSV and off this table.

Judgment's output is short, so Opus 5 at $25 per million output is still a cheap call, and it is the longform leader with an MCP Atlas score of 85.8% (xhigh). GLM 5.3 is the budget column, with the input-price caveat above.

Writing's balanced and budget columns are the same model. GLM 5.3 is the prose-per-dollar move from Luna. Opus 5 is the quality-max because it leads longform; Astra leads the short board and loses on longform, price, and speed. Grok 4.7 is the other writing candidate worth naming: Elo 2012.2, longform 83.0, $6 output, 500k context, `moderate` at 101 tok/s, and `permissive` on the October fiction studies.

Fable 5.1 is third on the short board (2155.3), second on longform (85.3), and 87.2% on MCP Atlas, at $10 / $50 and `slow` (66 tok/s). July left Fable 5 off the seeds as the most restrictive writer. UGI puts Fable 5 at W/10 1.2 (effort=low, tested 10 June 2026), which is `restrictive`, with a writing score of 71.93. Fable 5.1 is W/10 2.2 at the same setting, also `restrictive`, though its medium and high rows rise to 3.8 and 4.2. Fable stays off the bundles.

## Whether a seed should change

The four seeds are still served. None has to change because an id disappeared.

Two roles have a measured reason to change, and the change is an edit to the model-configuration doc, which the owner makes:

- `writing`, from `openai/gpt-5.6-luna` to `z-ai/glm-5.3`. Same output-price band, a large Elo gap, a higher longform score, and a faster band. UGI agrees that Luna is the weak drafter: writing 46.97 at low effort, against a 60–80 cluster, and W/10 2.2 is `restrictive`. GLM 5.3 is not on that board, so the move still rests on EQ-Bench. Worth a drafting trial before the seed moves.
- `structure`, from `google/gemini-3.5-flash-lite` to `deepseek/deepseek-v4.1-flash`. Faster, cheaper, similar short-form Elo.

`orchestration` should stay until Argon's speed is acceptable or GLM 5.3's input price is confirmed. `judgment` is the role where Opus 5 is easiest to justify, because the output is short and the longform lead is the literary signal this survey has. That is a proposal, not a seed edit.

## Caveats

UGI's questions are private, and W/10 mixes a direct refusal with drifting off the instruction. On the GPT rows, adherence sits at 1.5 while direct refusal is higher, so a combined 2.2 is a different event from Argon's 1.2. The labels follow the bands anyway. Test dates in the file run from October 2025 to 27 November 2026, so `ugi_writing` is not one day's measurement. The file was fetched on 3 December 2026.

The MCP Atlas page disagrees with itself. The comparison chart lists Gemini 4 Argon at 90.7% and the later models in the CSV. The key-metrics line still says the top pass rate is 83.6%, the findings section still names Claude Opus 4.5 at 62.3%, and the footer says "Updated April 8, 2026." The scores in the CSV are the chart. The stale lines are why those scores should be treated as what the page displayed, not as a clean dated measurement.

Z.ai list prices on this day look wrong next to July and next to the rest of the catalog. GLM 5.2 is $0.007 input and $5.80 output, against July's $0.80 / $2.50. GLM 5.3 input at $0.0697 is the same kind of figure. Output prices were used for the writing recommendation. Input prices were not.

Throughput is an upper bound across providers over one week. A single provider can be slower. The July anchors still match the bands: under 100 is `slow`, 100 through 250 is `moderate`, above 250 is `fast`. Gemini 3.5 Flash, the old `fast` anchor, measured 168 this day and is `moderate`. GLM 5.2 measured 306 and is `fast`.
