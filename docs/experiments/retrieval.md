# Retrieval experiments (Phase 3)

All runs: `uv run raven bench retrieval`. Every question searches all 34 videos through each
video's preferred chunks (turns_v2 for the 8 diarized videos, pause_v1 for the rest), k = 5,
the two golden sets (49 podcast + 31 monologue questions), embeddings `text-embedding-3-small`.
Reports are in `bench/results/*_retrieval.md` (not committed).

## Exp 1: BM25 vs dense vs fusion, with and without teaser dedupe (30 Dec 2026)

**Setup.** Two legs, each returning 50 candidates: `bm25` (Postgres `ts_rank_cd` on
`text_search`, 'simple' config, the query as an OR of its words minus a stopword list) and
`dense` (exact cosine). Methods: `dense`, `bm25`, `rrf` (k = 60), `wrrf:<w>` (BM25 weight w,
dense weight 1; w = 0.3 and 0.5), `split:<n>` (first n BM25 hits, then dense order; n = 1, 2),
each with and without `+dedupe`. Metrics as in the chunking benchmark; differences against
`dense` are paired bootstraps over questions (10,000 resamples).

Before the run 994 preferred chunks had no vector yet (858 turns_v2, 136 pause_v1); the benchmark embedded them (340 texts were not in
the cache, about 0.07M tokens, well under $0.01).

**Teaser dedupe, measured first.** A chunk is a teaser when at least a threshold share of its
8-word shingles recur in later chunks of the same video. Shares of the chunks I can check:

| video | teaser chunks (start-end s) : share | what else scores above 0.05 |
|---|---|---|
| YRCwfsryyLg (reference teaser 0-136) | 0-27 : 0.70, 27-52 : 0.55, 52-122 : 0.43 | one chunk 122-202 at 0.05 (14 s of teaser, then promo) |
| 5H0IvIbBVx8 (teaser ~0-155, not annotated) | 7 chunks 0-156 : 0.41, 0.23, 0.15, 0.31, 0.43, 0.22, 0.36 | nothing |
| CoolKWgGMiE, 5WOTYJKKits, vPvnzWoK24Q (annotated Nikhil) | CoolKW 5-34 : 0.53 (a real cold open, recurs at 132 s); the other two: none | nothing |

Across all 34 videos every chunk above 0.1 is in the first 5 minutes except one 9-second chunk
near the end of `-HkBwSazZsM` at 0.09. So there are no false positives at a threshold of 0.1 or
more, and the Raj teaser is fully found (3 of 3 chunks) at any threshold up to 0.43. 5H0IvIbBVx8
is found 7 of 7 at 0.15, 6 of 7 at 0.2, 4 of 7 at 0.3. **I set the threshold to 0.2**: all the Raj
teaser, 6 of 7 on the Ferrari one, no false positive anywhere, and a margin above the 0.09
outro chunk. The "original" of a teaser is the later chunk sharing the most shingles; a teaser
made from several clips has several (the Raj teaser's CIBIL clip points at 14:43, its
credit-sense clip at 30:00).

**Result** (all 80 questions; 95% CI of the difference to `dense` in brackets):

| method | hit@5 | MRR | recall@5 | coverage@800 | MRR vs dense | hit@5 vs dense |
|---|---|---|---|---|---|---|
| dense | 0.887 | 0.749 | 0.738 | 0.720 | - | - |
| **dense+dedupe** | 0.887 | 0.758 | 0.738 | 0.729 | +0.008 [0.000, +0.023] | 0 |
| bm25 | 0.512 | 0.380 | 0.336 | 0.344 | -0.369 [-0.466, -0.271] | -0.375 [-0.487, -0.250] |
| rrf | 0.825 | 0.663 | 0.644 | 0.580 | -0.086 [-0.167, -0.004] | -0.062 [-0.138, +0.013] |
| wrrf:0.3 | 0.850 | 0.744 | 0.678 | 0.667 | -0.006 [-0.067, +0.058] | -0.037 [-0.100, +0.013] |
| wrrf:0.3+dedupe | 0.850 | 0.745 | 0.678 | 0.667 | -0.005 [-0.066, +0.059] | -0.037 [-0.100, +0.013] |
| wrrf:0.5 | 0.850 | 0.706 | 0.664 | 0.672 | -0.044 [-0.113, +0.027] | -0.037 [-0.100, +0.025] |
| split:1 | 0.900 | 0.538 | 0.724 | 0.707 | -0.211 [-0.279, -0.141] | +0.013 [0.000, +0.037] |
| split:2 | 0.875 | 0.475 | 0.697 | 0.593 | -0.275 [-0.354, -0.194] | -0.013 [-0.050, +0.025] |

By set (hit@5 / MRR): podcast dense 0.816 / 0.642, dense+dedupe 0.816 / 0.656, bm25 0.408 /
0.273, wrrf:0.3 0.776 / 0.654; monologues dense 1.000 / 0.919, bm25 0.677 / 0.549, wrrf:0.3
0.968 / 0.885. The `+dedupe` rows of the other methods are within 0.003 MRR of their plain rows
(the full grid is in the report).

**Questions that flip** (first relevant rank, dense -> bm25; - = not in the top 5): BM25 finds
`pod_kamath_relationships_badshah` (dense 37 -> BM25 3) and `pod_arora_long_short` (- -> 1),
the two where the golden answer shares rare words with the question and the dense vector
drifts. It loses 32 others (dense finds them in the top 5, BM25 does not; e.g. `pod_srinivas_regulation`
dense 1, BM25 6), usually because its OR query lets common words outvote the one that matters.
Dedupe changes three questions, all for the better: `pod_rath_lfp_fires` 3 -> 2,
`pod_tang_sodium_cars` 2 -> 1, `pod_mayya_india_disrupted` MRR 0.071 -> 0.077.

**What I read from it**
- **Dense alone is the best simple method.** Every combination is at best level with it
  (wrrf:0.3, MRR -0.006, CI [-0.067, +0.058]) and none beats it with a CI clear of zero; plain
  `rrf` is clearly worse (MRR -0.086). The golden questions are paraphrases ("how did X answer
  when Y asked about ..."), where meaning beats keywords; BM25 mostly adds noise to the top 5.
- **`split:n` raises hit@5 a little (split:1 +0.013) and wrecks MRR (-0.21)**, because the
  BM25 hit is placed first even when it is wrong. As a way to fill a candidate set for a
  reranker it may still be worth trying (Exp 2 uses the fused top 30).
- **Dedupe never hurts here** (no hit lost, 3 questions improve) and matters more for
  questions whose answer is in a teaser (the golden set has few). The lower CI bound is 0.000,
  so it is not a proven gain; I keep it because it can only remove duplicates of text that
  appears again later.

**Decision (rule in the overnight plan):** nothing beats `dense` with a CI clear of zero, so
production search is `dense+dedupe` (`retrieval_method` in `config.py`). The BM25 leg stays in
the code for a keyword fallback and for Exp 2's candidate set.

**Caveats.** The golden questions were written for the chunker benchmark, from the answers, so
they are paraphrase-heavy; real users type more keyword-like questions (names, numbers,
tickers) where BM25 should do better. The BM25 query could be made stricter (require the rare
terms, weight by idf); I did not tune it on these questions. With 80 questions a +0.02 MRR
difference is below what the CIs can see.

## Exp 2: LLM listwise reranker over the fused top 30 (30 Dec 2026)

**Setup.** `retrieval.rerank.LLMReranker` (prompt `rerank_v1`): gpt-4.1-mini sees the question and
the top 30 candidates of the base method, each as a number, its chapter title, the people
speaking and the text cut to N words, and returns the numbers best first as JSON. Anything
unknown, repeated or missing falls back to the fused order; malformed output returns the fused
order. Answers are cached by the exact prompt. Run with `bench retrieval --method ... +rerank`
on both golden sets (80 questions, k = 5, all videos). Cost and latency come from the paid
(uncached) calls of the run.

**Result** (95% CI of the difference to `dense` in brackets):

| method | words | hit@5 | MRR | recall@5 | coverage@800 | MRR vs dense | cost / query | latency p50 / p95 |
|---|---|---|---|---|---|---|---|---|
| dense | - | 0.887 | 0.749 | 0.738 | 0.720 | - | - | - |
| dense+dedupe | - | 0.887 | 0.758 | 0.738 | 0.729 | +0.008 [0.000, +0.023] | - | - |
| dense+dedupe+rerank | 120 | 0.925 | 0.874 | 0.821 | 0.820 | +0.125 [+0.058, +0.197] | $0.00204 | 2.2 / 3.2 s |
| dense+dedupe+rerank | 90 | 0.900 | 0.850 | 0.793 | 0.783 | +0.100 [+0.025, +0.178] | $0.00167 | 2.3 / 4.1 s |
| rrf+dedupe | - | 0.825 | 0.663 | 0.644 | 0.580 | -0.086 [-0.167, -0.004] | - | - |
| rrf+dedupe+rerank | 120 | 0.900 | 0.893 | 0.791 | 0.794 | +0.143 [+0.072, +0.218] | $0.00204 | 2.2 / 3.2 s |

By set: podcasts (49) dense MRR 0.642 -> 0.864 (120 words; hit@5 0.816 -> 0.898, CI of hit
[+0.020, +0.163]); with 90 words 0.850 overall, and the monologue set (31, dense hit@5 1.000,
MRR 0.919) falls to hit@5 0.903 / MRR 0.838 (MRR vs dense -0.081 [-0.186, +0.022]; the 120-word
run: 0.968 / 0.891, -0.028 [-0.114, +0.055]). Costs are the paid calls of one run
(160 calls $0.326 for the first, 80 calls $0.134 for the 90-word one).

**Questions that flip** (first relevant rank, dense -> dense+dedupe+rerank at 90 words; - = not
in the top 5): rescued: `pod_banga_mastercard_code` - -> 1, `pod_khosla_ai_tutor` - -> 1,
`pod_mayya_india_disrupted` - -> 2 (the one the chunk variants of chunking Exp 6 could not
move), `pod_birla_met_wife` 5 -> 1, `pod_arora_compute_hack`, `pod_kamath_ai_5trillion`,
`pod_rath_lfp_fires`, `pod_khosla_sceptic`, `pod_bedi_dailyhunt`, `chip_winners` 3 -> 1. Lost:
`golden_visa_cost` 1 -> -, `dip_screen` 3 -> -, `openai_run_rate` 3 -> -, `anthropic_ipo` 1 -> 4
(all monologues).

**What I read from it**
- **The reranker is the biggest gain of the night**: MRR +0.10 to +0.14 over dense with a CI
  clear of zero, almost all of it on podcasts, where the first relevant chunk was often rank 3
  and now is rank 1 (it prefers the passage where the named person is speaking, which is what
  the prompt asks for). It helps whether the candidates come from dense alone or from RRF
  (0.874 vs 0.893 MRR, no clear difference), so the simpler `dense` candidates stay.
- **It costs hit@5 on monologues** (finance explainers with several similar chunks about the
  same stock): 3 questions lost out of 31 (hit@5 1.000 -> 0.903), a drop that is inside the noise (CI touches zero)
  but I would not call it free. Exp 1's rule leaves BM25 out, so those lost questions had no
  second leg to fall back on.
- **Cost is the real constraint.** At 120 words a query costs $0.00204, just above the
  $0.002 limit of the rule; at 90 words $0.00167 and MRR is 0.024 lower. Latency is 2-4 s per
  query, added to the agent's own 5-8 s.

**Decision (rule in the overnight plan):** keep the reranker, at **90 words** (`rerank_words` in
`config.py`), because the rule needs MRR up with a CI clear of zero (+0.100 [+0.025, +0.178])
and cost <= $0.002 a query ($0.00167); the 120-word version is better but over the cost limit.
Production `retrieval_method` becomes `dense+dedupe+rerank`. **For Yash:** the monologue loss and
the 120-vs-90 words trade are worth a look; setting `RETRIEVAL_METHOD=dense+dedupe` switches
the reranker off.

## Exp 3: the speaker filter hid the person's own answers (30 Dec 2026)

**What Yash saw.** "What are Nikhil Kamath's views on marriage?" came back "Not discussed in
these episodes", although Badshah (8:54) and Ranbir Kapoor (31:23) both ask Nikhil about it in
`5WOTYJKKits`. It is the same failure as `pod_kamath_marriage_ranbir` in agent Exp 3.

**Trace** (`scripts/trace_ask.py`, Yash's run). The plan was one search, "Nikhil Kamath marriage
views", with `speaker = Nikhil Kamath`. Dense returned 50 candidates over all 34 videos: 18 of
the top 30 are from `5WOTYJKKits`, but they are the guests' answers (Nikhil holds 0-29% of
each), and neither gold moment (534-591 s, 1883-1939 s) is in the top 30. After the reranker,
the speaker filter (then: Nikhil > 50% of the chunk) kept 1 chunk, a 15 s remark in `-HkBwSazZsM`,
and the agent abstained on it.

**Why.** Three things in `search(speaker=...)`, all mine to fix:
1. **The filter ran last, on a shallow pool.** It filtered the top 50 of everyone's chunks after
   the reranker; the "look 20x deeper" in the code never happened because each leg is capped at
   50 candidates. In an episode where every guest talks about marriage, the host's own answers
   rank below the guests' and never reach the filter.
2. **"More than half" is too strict for answers.** A turns_v2 chunk keeps a question with its
   answer, so the answerer often has under half of it: Nikhil holds 45-51% of the Ranbir
   exchange depending on the chunk edges (offline, from the exported turns).
3. **The name was searched as text.** "Nikhil Kamath" is in the filter, not in what he said.

**Change** (`raven.retrieval.legs`, `search`, `tools`):
- Both legs take `speakers` and search only chunks whose `speakers` tag names the person (SQL,
  GIN-indexed); then the share rule; then the reranker orders what is left.
- Share rule: keep a chunk where the person speaks >= 30% of it **or** >= 15 s of it
  (`SPEAKER_MIN_SHARE`, `SPEAKER_MIN_SECONDS`); a passing "hmm" still doesn't count.
- The person's name (and "'s") is removed from the text the legs search; the reranker still
  gets the full question.
- Tests: the Q&A chunk is now found for both the asker and the answerer; a chunk where Raj
  speaks under 15 s and 30% is dropped; the reranker only sees filtered chunks and the name is
  not embedded. Suite: 648 passed.

**Result (Yash's runs, 30 Dec):** `raven ask` now answers with four claims at 9:17, 31:36,
31:47 and 32:36 of `5WOTYJKKits`, all credited to Nikhil (verified). In `bench answers` (agent
Exp 4) citation hit rises 0.863 -> 0.925, false abstentions 6 -> 4, judge correctness
0.869 -> 0.925; five "what did X say" questions flip to right. Attribution 39 / 40: the one
miss is a drafting error the validator removes (agent Exp 4), not a chunk the looser rule let
in. Kept, with the thresholds as set.
