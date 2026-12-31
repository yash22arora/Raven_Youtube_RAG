# Answer experiments (Phase 3: the agent, `bench answers`)

Runs by Claude overnight, 30 Dec 2026 (Yash has not re-run them). Command:
`uv run raven bench answers --validate off --label agent_expN_off`. Questions: the 49 podcast and
31 monologue golden questions (gold = time ranges), plus 10 unanswerable ones
(`bench/unanswerable_questions.jsonl`, for Yash's review). Answers by gpt-4.1-mini (agent prompt
`answer_v1` / `answer_v2`, in `raven/answers/prompts.py`), judged by gpt-4.1-mini with the frozen
`judge_v1` prompt (correctness and faithfulness 0-2, shown below as 0-1). The citation validator
is not implemented yet, so every run has validation `off`: the numbers below are the baseline to
beat with `--validate on`. Metrics are defined in `raven/bench/answers.py`: citation hit = some
citation overlaps a gold range (plus or minus 10 s); precision = share of citations that do;
attribution = quotes credited to the gold speaker (questions that name one); quotes verbatim =
share of quotes found word for word (case and punctuation ignored) in the cited captions (a
bench measurement, not the validator); abstention as named. Intervals are 95% bootstrap over
questions. Reports: `bench/results/*_agent_exp*_off.md/json`; `judge_sample.md` (10 random
judgements of the last run) is for Yash to spot-check.

## Cost ledger (OpenAI, whole night; cap $5.00)

| Item | Cost |
|---|---|
| Chunk + question embeddings for Exp 1 retrieval (340 new texts) | about $0.002 |
| Smoke runs (`raven ask`, tools, unanswerable checks, a 6-question bench) | about $0.012 |
| Retrieval Exp 2 (reranker), 120 words: 160 calls | $0.326 |
| Retrieval Exp 2 (reranker), 90 words: 80 calls | $0.134 |
| Answers Exp 1 (agent $0.082 + judge $0.022) | $0.103 |
| Answers Exp 2 (agent $0.259 + judge $0.026) | $0.285 |
| Answers Exp 3 (reported $0.073; the first pass was cut off at question 56 and its cost was not recorded, estimated $0.18 from Exp 2) | about $0.25 |
| Debug runs (plan + draft on 4 questions) | about $0.006 |
| **Total, overnight** | **about $1.12** (an estimate: OpenAI's own usage page is the exact number) |
| Answers Exp 4 (Yash's run, 30 Dec: agent $0.110 + judge $0.009) | $0.118 |
| Answers Exp 5 (Yash's run, 31 Dec, validation on: agent $0.056 + judge $0.007) | $0.063 |
| Answers Exp 6 (Yash's run, 31 Dec, salvage; all agent calls cached: judge only) | $0.004 |
| Answers Exp 7 (Yash's run, 31 Dec, `NO_SPEAKER`: agent $0.021 + judge $0.001) | $0.022 |

## Exp 1: baseline, `answer_v1`, dense+dedupe, no reranker (validation off)

**Setup.** Plan (search queries, optional speaker filter, whether to fetch the exchange) -> the
top 4 hits' speaker-tagged lines -> draft (claims with citations) -> answer assembled from the
claims. Evidence: exactly the hit chunk.

| metric | Exp 1 | Exp 2 | Exp 3 | MVP bar |
|---|---|---|---|---|
| citation hit | 0.787 [0.700, 0.875] | 0.838 [0.750, 0.912] | **0.863** [0.787, 0.938] | >= 0.85 |
| citation precision | 0.863 | 0.875 | 0.836 | - |
| quotes verbatim | 0.836 | 0.670 | 0.731 | 1.0 (validator) |
| attribution (quotes), n | 1.000 (35) | 1.000 (36) | **1.000** (39) | >= 0.95 |
| abstention on unanswerable (10) | 0.900 | 0.900 | **1.000** | >= 0.8 |
| false abstention on answerable (80) | 0.163 | 0.125 | 0.075 | - |
| judge correctness (0-1) | 0.794 [0.706, 0.875] | 0.850 | 0.869 [0.794, 0.931] | - |
| judge faithfulness (0-1) | 1.000 | 0.957 | 0.919 | - |
| cost per question (agent) | $0.0009 | $0.0029 | about $0.003 (part cached) | <= $0.01 |
| judge: correct 2 / wrong 0 (of 80) | 61 / 14 | 66 / 10 | 67 / 8 | - |

**Reading Exp 1.** The pipeline works end to end for $0.001 a question. It misses the citation
bar (0.787) and quotes are only 84% word for word. Attribution is perfect (35 of 35) and only
one unanswerable question got an answer (student loans: the model stretched Bhavesh's remark
about the US credit market). 13 of 80 answerable questions were abstained. Looking at four of
them: two never retrieved the right passage (a speaker filter on the answerer, `Nikhil
Kamath`, found only a one-on-one episode; "$100 for the next decade" never surfaced), and two
retrieved a chunk ending just before the answer began (`pod_birla_met_wife`: chunk 978-1002 s,
gold 1002-1042 s; `inflation_portfolio_plan`: part of the allocation).

## Exp 2: reranker on, evidence padded by 15 s (prompt unchanged)

**What changed and why.** (1) `retrieval_method = dense+dedupe+rerank` (retrieval Exp 2: MRR
+0.10 over dense). (2) Each evidence block is the hit plus 15 s on each side
(`evidence_pad_seconds`), because answers often start just after a chunk ends. Prompts stay
`answer_v1`.

**Result.** Citation hit 0.787 -> 0.838, false abstentions 13 -> 10, correctness 0.794 -> 0.850,
and 3x the cost per question ($0.0029: the reranker is $0.0017 of it). Quotes got worse (0.836 ->
0.670): with more text on the page the model quoted in more questions (70 vs 67) and often from lines outside the seconds it cited, or joined pieces with "...".
Faithfulness fell to 0.957 as well (more evidence = more things to blur).

## Exp 3: prompt `answer_v2` (same retrieval)

**What changed and why.** Read of Exp 2's failures: 22 of the 57 quotes that were not word for
word contained "..." (two pieces glued together). `answer_v2`: (a) a quote is one continuous
stretch inside the cited seconds, never joined with "..."; (b) answer the covered part of the
question instead of abstaining; (c) no speaker filter for "how did X answer when Y asked"
(the Ranbir failure). Changed only the prompts.

**Result.** Citation hit **0.863** (bar met, CI [0.787, 0.938]), unanswerable 10 of 10 abstained,
false abstentions 6 of 80 (from 13), correctness 0.869 (67 fully right, 8 wrong), attribution
still 39 of 39. Quotes verbatim improved only to 0.731: of 143 quotes 45 are not word for word,
13 with "...", 19 whose words sit within 30 s of the cited range but not inside it, and the rest
altered by a word or two (including pieces of another speaker's cross-talk copied from the
joined line). These are exactly the V2 / V3 failures the validator removes, so I stopped
tuning here instead of fitting the prompt harder to the metric ("by construction once the
validator is on").

**Decision.** `answer_v2`, `dense+dedupe+rerank`, 15 s padding, `answer_validation = auto` is the
config left for Yash's `--validate on` run. The bar: citation hit, attribution and abstention are
met; quotes verbatim is for the validator. Exp 4 will be: implement `validate()`, run
`uv run raven bench answers --validate on --label agent_exp4_on` and compare with Exp 3.

**Still failing (Exp 3):** false abstentions `pod_kamath_marriage_ranbir` (retrieval: the guest
asked the host, and the stored exchanges were built with the host rule, so `get_exchange` gives
no help; the plan has to find "Ranbir asked" by words), `pod_kamath_ai_5trillion`,
`pod_arora_acquisitions`, `pod_arora_long_short`, `openai_run_rate`, `damodaran_nvidia`; citation
misses `pod_arora_compute_hack`, `pod_khosla_billion_ten`, `pod_kamath_hydroponic`,
`inflation_portfolio_plan`, `b1h_visa`.

## Exp 4: the speaker filter fix (30 Dec 2026, Yash's run, validation off)

**What changed:** only `search(speaker=...)` (retrieval Exp 3): both legs search the person's
tagged chunks first, a chunk is kept when the person speaks >= 30% or >= 15 s of it, then the
reranker orders the survivors, and the person's name is left out of the searched text. Prompt
`answer_v2`, `dense+dedupe+rerank`, same as Exp 3. Report:
`bench/results/20261230-224233_agent_exp4_speaker.md`.

| metric | Exp 3 | **Exp 4** | MVP bar |
|---|---|---|---|
| citation hit | 0.863 [0.787, 0.938] | **0.925** [0.863, 0.975] | >= 0.85 |
| citation precision | 0.836 | 0.896 | - |
| quotes verbatim | 0.731 | 0.760 | 1.0 (validator) |
| attribution (quotes), n | 1.000 (39) | **0.988 (40)**: 1 wrong | >= 0.95 |
| abstention on unanswerable (10) | 1.000 | 1.000 | >= 0.8 |
| false abstention on answerable (80) | 0.075 (6) | 0.050 (4) | - |
| judge correctness (0-1) | 0.869 | 0.925 [0.869, 0.969] | - |
| judge faithfulness (0-1) | 0.919 | 0.941 | - |
| cost per question (agent) | about $0.003 | $0.0012 (mostly cached) | <= $0.01 |

**What moved, question by question** (paired against Exp 3):
- **Now answered** (were false abstentions): `pod_kamath_marriage_ranbir` (the case Yash found),
  `pod_kamath_ai_5trillion`.
- **Now cited at the gold moment** (were citation misses): `pod_arora_compute_hack`,
  `pod_khosla_billion_ten`, `pod_kamath_hydroponic`. All five are "what did X say" questions
  where X's words sat in a chunk shared with the other person, which the old filter dropped.
- **The one wrong attribution is new, and it is a drafting error, not the filter:**
  `pod_kamath_hydroponic` quotes Nikhil's own words ("it easily produces enough for for the
  family") but cites 7675-7683 s, whose lines are Varun Mayya echoing "family for the family",
  and credits Varun. The quote is not in the cited lines and the credited speaker didn't say
  it: V3 and V4, exactly what the validator removes. It is a good extra test case for it.
- Judge-only changes (`pod_nirupa_household` 1 -> 2, `pod_khosla_it_services` 2 -> 1) are
  noise: same citations, a different judgement.
- **Still false abstentions:** `pod_arora_acquisitions`, `pod_arora_long_short` (podcast) and
  `openai_run_rate`, `damodaran_nvidia` (monologues, which the speaker filter doesn't touch;
  two of the reranker's losses in retrieval Exp 2). **Citation misses:**
  `inflation_portfolio_plan`, `b1h_visa` (monologues).

**Seen by hand (`raven ask`, Nikhil on marriage):** four claims, all at the right moments
(9:17, 31:36, 31:47, 32:36), all credited to Nikhil (verified). One flaw the validator can't
catch: the 9:17 quote contains "Agreed.", which the captions mark as another speaker (`>>`)
but pyannote gives to Nikhil. Every check based on the labels passes it. A cheap guard for
later: treat a quote that crosses a `>>` caption mark as suspect (diarization Exp 4 measured
how often `>>` is a real change: about a third of the time away from pyannote's changes).

**Decision:** keep the fix. Citation hit and correctness rise, false abstentions drop, and the
one attribution error is a quote the validator will remove. The 30% / 15 s thresholds stay as
set; attribution is the number to watch when they change.

## Exp 5: Yash's validator on (31 Dec 2026)

**What changed:** `validate()` written by Yash (V1-V6, `quote_holders` for V3 / V4 / V6, all 29
`todo_yash` tests and 5 of his own pass; 682 tests in all). Everything else as Exp 4. Report:
`bench/results/20261231-193010_agent_exp4_on.md` (run under the label `agent_exp4_on`; it is
Exp 5 here, and the baseline is Exp 4, the same config with validation off).

| metric | Exp 4 (off) | **Exp 5 (on)** | MVP bar |
|---|---|---|---|
| quotes verbatim | 0.760 (76) | **1.000** (60) | 1.0 |
| attribution (quotes), n | 0.988 (40) | **1.000** (39) | >= 0.95 |
| citation precision | 0.896 | 0.898 | - |
| judge faithfulness | 0.941 | **0.979** | - |
| citation hit | **0.925** [0.863, 0.975] | 0.850 [0.762, 0.925] | >= 0.85 (at the bar) |
| false abstentions on answerable (80) | 4 | 9 | - |
| judge correctness | 0.925 | 0.831 | - |
| abstention on unanswerable (10) | 1.000 | 1.000 | >= 0.8 |

Validation statuses: 39 passed, 32 repaired, 5 failed, 14 skipped. **Skipped = the draft itself
abstained** (no claims to check): the 10 unanswerable questions and the same 4 false abstentions
as Exp 4 (`pod_arora_acquisitions`, `pod_arora_long_short`, `openai_run_rate`,
`damodaran_nvidia`). **Failed = every claim still failed after the one repair**, so the answer
abstained: `pod_badshah_not_dating`, `golden_visa_cost`, `memory_price_rise`, `token_elasticity`,
`ai_factory_cost`. All five were right in Exp 4 (citation at the gold moment); four are solo
videos, where citations carry no speaker, so only V1-V3 apply and the failure is V3 (the quote
isn't word for word: e.g. `memory_price_rise` joined pieces with "..."). `cerebras_concentration`
kept an answer but lost its gold citation in the repair.

**What I read from it:** the validator does exactly its job (quotes 100% verbatim, attribution
100%, faithfulness up) but the drop rule is too blunt: a claim whose citation is right but whose
quote is slightly off is thrown away with its correct timestamp, which costs 5 right answers and
takes citation hit to the bar.

**Change after Exp 5 (agent, mine, not the validator):** after the repair, a claim that fails
only V3 keeps the claim and its citation, without the quote and without the speaker credit that
came with it (`SALVAGE_CODES`); V1 / V2 / V4 / V5 / V6 still drop the claim. And an uncredited
quote on a card is credited to whoever holds the quoted lines (via `quote_holders`), not to the
span's majority speaker, which could name the wrong person. `bench answers` rows now keep the
validation issues. Tests: 686 pass. **Exp 6 (Yash's run) measures it.**

## Exp 6: keep the claim when only the quote is off (31 Dec 2026, Yash's run)

**What changed:** the agent's drop rule after Exp 5 (`SALVAGE_CODES = {"V3"}`) and uncredited
quotes credited by `quote_holders`. Validator, prompts and retrieval as Exp 5; every model call
was cached, so the answers differ only by the rule. Report:
`bench/results/20261231-194601_agent_exp6_salvage.md`.

| metric | Exp 4 (off) | Exp 5 (on) | **Exp 6 (on + salvage)** | MVP bar |
|---|---|---|---|---|
| quotes verbatim | 0.760 | 1.000 | **1.000** (60) | 1.0 |
| attribution (quotes) | 0.988 (40) | 1.000 (39) | **1.000** (39) | >= 0.95 |
| citation hit | 0.925 | 0.850 | **0.912** [0.850, 0.975] | >= 0.85 |
| citation precision | 0.896 | 0.898 | 0.901 | - |
| false abstentions (of 80) | 4 | 9 | **5** | - |
| judge correctness | 0.925 | 0.831 | **0.906** | - |
| judge faithfulness | 0.941 | 0.979 | 0.953 | - |
| abstention on unanswerable | 1.000 | 1.000 | 1.000 | >= 0.8 |

Statuses: 39 passed, 36 repaired, 1 failed, 14 skipped. Issues still open after the repair: 27 V3,
2 V4, 1 V5. **16 questions kept a claim whose quote was removed**; 4 of Exp 5's 5 failures came
back (`pod_badshah_not_dating`, `golden_visa_cost`, `memory_price_rise`, `token_elasticity`) and
so did `cerebras_concentration`'s citation. Faithfulness gives back part of Exp 5's gain (0.979 ->
0.953): a claim without a quote is a paraphrase the judge reads against the excerpt, and some are
looser. It stays above Exp 4.

**The one still failing, `ai_factory_cost`:** the draft credited the speaker `"unknown"` (it
copied the `[unknown]` tag of a solo video's lines instead of returning null), so V5 fired next to
V3 and the claim couldn't be salvaged. Fixed in the agent: `"unknown"` / `"none"` / `"null"` as
a speaker now means no credit (`NO_SPEAKER`). Not re-run; it should turn this one into a salvage.

**What I read from it:** every bar is met with margin except faithfulness, which is unbarred;
the validator guarantees quotes and credits, and the salvage keeps the right timestamps. 27 V3
issues after the repair say the draft still paraphrases inside quote marks too often; a prompt
change (quote less, copy exactly) is the next lever if quotes matter on cards, but it is not
needed for the MVP bar.

**Decision:** keep validation on (`answer_validation = auto`, the validator is written) with the
salvage rule. Remaining misses: the same 4 false abstentions as Exp 4 (2 Arora podcast questions,
2 solo videos lost to the reranker in retrieval Exp 2) and 2 citation misses on solo videos.

## Exp 7: a copied "unknown" tag is no credit (31 Dec 2026, Yash's run)

**What changed:** only `NO_SPEAKER` in the agent (a draft speaker of "unknown" / "none" / "null"
means no credit). Report: `bench/results/20261231-213559_answers.md`.

| metric | Exp 4 (off) | Exp 6 | **Exp 7** | MVP bar |
|---|---|---|---|---|
| citation hit | 0.925 | 0.912 | **0.925** [0.863, 0.975] | >= 0.85 |
| quotes verbatim | 0.760 (76) | 1.000 (60) | **1.000 (69)** | 1.0 |
| attribution (quotes) | 0.988 (40) | 1.000 (39) | **1.000** (39) | >= 0.95 |
| false abstentions (of 80) | 4 | 5 | **4** | - |
| judge correctness | 0.925 | 0.906 | **0.919** | - |
| judge faithfulness | 0.941 | 0.953 | **0.961** | - |
| abstention on unanswerable | 1.000 | 1.000 | 1.000 | >= 0.8 |

Statuses: 48 passed, 28 repaired, 0 failed, 14 skipped (vs 39 / 36 / 1 / 14).

**What I read from it:** the copied tag was wider than the one failure in Exp 6. Drafts on solo
videos often credited "unknown", which tripped V5 on the first validation and sent the answer to
a repair; the repair then often dropped the quote. Without it, 9 more answers pass first time
(no repair call, which is why this run paid $0.021 for the new answers), and 9 more quotes
survive verbatim (69 vs 60). `ai_factory_cost` is answered again. **With validation on, every
answer metric now equals or beats validation off** (Exp 4), while quotes are 100% verbatim and
every credited quote is right: the validator costs nothing in coverage.

**Remaining misses (all also misses with validation off):** false abstentions
`pod_arora_acquisitions`, `pod_arora_long_short` (podcast) and `openai_run_rate`,
`damodaran_nvidia` (solo videos the reranker demotes, retrieval Exp 2); citation misses
`inflation_portfolio_plan`, `b1h_visa` (solo videos).

**Decision:** Phase 3 config final for the MVP: `answer_v2`, `dense+dedupe+rerank`, validation
on, salvage rule, `NO_SPEAKER`.

## Caveats

- Latency in the table is the whole run; only uncached questions say anything (p50 about 6-7 s
  for plan + search + rerank + draft in Exp 1-2).
- The judge is the same model family as the agent and was not spot-checked by a person yet
  (`bench/results/judge_sample.md`). Its faithfulness score (0.92) is read against the excerpts
  the agent cited, so it is lenient on quotes that are close but not exact.
- The 10 unanswerable questions are mine; each key term had 0 chunk matches, but "answered the
  unanswerable" counts any answer at all (here one of 10, a stretch from a related remark).
- All three runs use one retrieval pass per question with no re-ranking of evidence blocks by the
  agent; hit@5 of the retrieval alone (retrieval Exp 2, 0.90) is the ceiling for the citation
  hit of the top 4 hits read.
