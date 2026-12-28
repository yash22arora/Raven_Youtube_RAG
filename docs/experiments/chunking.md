# Chunking experiments

Each entry records one run of `uv run raven bench chunkers` on my Mac. The full reports are in `bench/results/`.

## Exp 1: first benchmark run (19 Dec 2026, golden set v1)

**Setup**
- **Corpus:** 23 videos: 11 Akshat Shrivastava, 9 Ticker Symbol: YOU and 3 Nikhil Kamath Clips. All have English auto-captions.
- **Chunkers:** `pause_v1`, `semantic_v1`, `semantic_v2` and `time_window_v1`.
- **Questions:** 31 questions with 42 gold time ranges.
- **Retrieval:** `text-embedding-3-small` with exact cosine search, k = 5, a token budget of 800 and 50 candidates. A chunk counts as relevant if it overlaps a gold range by at least 3 s.
- **Report:** `bench/results/20261219-200408_chunkers.md`.

| chunker | hit@5 | MRR | recall@5 | MAP@5 | coverage@5 | tokens@5 | coverage@800 | chunks/answer |
|---|---|---|---|---|---|---|---|---|
| pause_v1 | 0.968 | 0.801 | **0.800** | **0.652** | 0.818 | 1042 | **0.789** | **2.36** |
| semantic_v1 | **1.000** | 0.781 | 0.676 | 0.555 | 0.750 | 669 | 0.763 | 3.52 |
| semantic_v2 | 0.903 | 0.813 | 0.668 | 0.609 | 0.739 | 921 | 0.705 | 2.65 |
| time_window_v1 | 0.968 | **0.838** | 0.741 | 0.622 | **0.890** | 1189 | 0.782 | 2.87 |

coverage@800 by question type:

| chunker | number (15) | explanation (9) | opinion (6) | comparison (1) |
|---|---|---|---|---|
| pause_v1 | **0.963** | 0.723 | 0.467 | 0.701 |
| semantic_v1 | 0.881 | 0.632 | **0.653** | 0.832 |
| semantic_v2 | 0.846 | 0.537 | 0.580 | 0.862 |
| time_window_v1 | 0.887 | **0.805** | 0.451 | 1.000 |

**What I read from it**
- **No clear winner yet.** I ran a paired bootstrap (10,000 resamples) on coverage@800 for each pair of chunkers. Every 95% interval crosses zero. For example, `pause_v1` minus `time_window_v1` is +0.006, with an interval of [-0.10, +0.13]. With 31 questions, a gap smaller than about 0.1 can't be told apart from noise.
- **`semantic_v2` did worst on nearly every metric.** Raising the cut-off to the 95th percentile made fewer, longer chunks. Those chunks cut through more answers, and it missed 3 questions outright.
- **`semantic_v1` found something relevant for every question (hit@5 = 1.0), but split each answer into about 3.5 chunks.** That's why its recall@5 is only 0.68. The best-case metrics flatter it.
- **`time_window_v1` has the best MRR and coverage@5, but it also returns the most tokens (1189).** The 15 s overlap means roughly a quarter of what it returns is repeated text. At a fixed token budget its lead disappears (0.782 against 0.789).
- **`pause_v1` has the best recall@5 and MAP, and keeps answers in the fewest chunks (2.36).** It's clearly best on number questions (0.96). A short fact usually fits inside one pause-bounded chunk.
- **Opinion questions are weak for every chunker (0.45–0.65).** These answers are spread across a video, or across several videos. Chunking alone probably won't fix that; it's a job for the retrieval step: hybrid search, reranking and query rewriting.

**Checking the misses: the golden set was missing answers**

I read every chunk that any chunker ranked 1st or 2nd but that the labels marked as wrong (93 in all). In 14 of the 31 questions, some of those "wrong" chunks really did answer the question:
- **The same answer in a second video.** Micron's 2027 supply being "75% sold out, take-or-pay" is also in `igFvNYGXClg`. The RAM going from $80 to $400 is also in `0Fuxa5V-YnY`.
- **The answer stated earlier in the video than the range I labelled.** The "don't die" rules are at 0:00. The Cerebras short report's "wear out in about two years" is at 3:31. "Keep at least 20% cash" is in the intro.
- **The answer running on past where my range ended.** This was the case for the B1H visa, UAE tax residency, token elasticity, Anthropic's "wait for the first earnings report", the inflation allocation (60% QQQ, 40% S&P) and the reasons for Nifty's 1999–2009 run.

I built v1 by searching for key terms, which misses answers that are worded differently. The retrievers found them, so v1 was penalising chunkers for being right. That makes these v1 numbers a lower bound, and I won't pick a chunker from them.

The standard fix is what search evaluation benchmarks such as TREC call pooling. I combine the top results from every system, judge each against the raw captions, and add any real answers to the gold set. Golden set v2 has the same 31 questions with 52 ranges (up from 42).

**Next:** rerun on v2. It costs nothing, because every chunk and question embedding is already cached. Then compare the chunkers again on coverage@800 and recall@5, with the bootstrap intervals.

## Exp 2: rerun on golden set v2 (19 Dec 2026)

**Setup:** the same as Exp 1, with golden set v2 (31 questions, 52 ranges). Every embedding came from the cache: 31 hits, 0 paid. Report: `bench/results/20261219-201208_chunkers.md`.

| chunker | hit@5 | MRR | recall@5 | MAP@5 | coverage@5 | tokens@5 | coverage@800 | chunks/answer |
|---|---|---|---|---|---|---|---|---|
| pause_v1 | 1.000 | 0.919 | **0.824** | **0.740** | 0.857 | 1042 | **0.828** | 2.87 |
| semantic_v1 | 1.000 | 0.906 | 0.627 | 0.616 | 0.719 | 669 | 0.737 | 4.74 |
| semantic_v2 | 1.000 | 0.911 | 0.683 | 0.648 | 0.763 | 921 | 0.717 | 3.58 |
| time_window_v1 | 1.000 | **0.941** | 0.736 | 0.702 | **0.922** | 1189 | 0.803 | 3.61 |

Paired bootstrap, `pause_v1` minus each other chunker. The number in brackets is the 95% interval; "yes" means the interval doesn't cross zero.

| comparison | coverage@800 | recall@5 | MAP@5 |
|---|---|---|---|
| vs time_window_v1 | +0.025 [-0.07, +0.13] | **+0.087 [+0.01, +0.17]**, yes | +0.037 [-0.05, +0.12] |
| vs semantic_v1 | **+0.091 [+0.01, +0.18]**, yes | **+0.196 [+0.11, +0.28]**, yes | **+0.124 [+0.02, +0.23]**, yes |
| vs semantic_v2 | **+0.111 [+0.03, +0.19]**, yes | **+0.141 [+0.07, +0.22]**, yes | +0.092 [-0.02, +0.20] |

coverage@800 by question type: number 0.95 (`pause_v1`) against 0.89 (`time_window_v1`); explanation 0.74 against 0.77; opinion 0.67 against 0.61.

**What I read from it**
- **Every chunker finds at least one relevant chunk for every question (hit@5 = 1.0).** The misses in Exp 1 were all label gaps. Once the labels were fixed, hit@5 and MRR stopped telling the chunkers apart. Only the metrics that count every relevant chunk still separate them.
- **Both semantic chunkers lose to `pause_v1` on coverage@800 and recall@5, and the bootstrap intervals clear zero.** They split each answer into 3.6–4.7 chunks, so five results cover less of the answer. They also cost an embedding call for every caption segment at ingest.
- **`pause_v1` and `time_window_v1` tie on coverage@800.** `pause_v1` has better recall@5 (+0.087, interval above zero). `time_window_v1`'s higher coverage@5 comes from returning 15% more tokens, because of its overlap.
- **The hard questions are the same for every chunker.** Answers that are spread out (Jensen with 9 relevant chunks, cash at all-time highs with 8, Google over Nifty) stay at 0.3–0.6. With k = 5 there aren't enough slots for every piece. That's a job for the retrieval step (hybrid search, reranking, merging neighbouring chunks), not for chunking.

**Decision:** `pause_v1` becomes the default chunker. `time_window_v1` stays as the baseline to compare against. The semantic chunkers stay in the code and the benchmark, but they're out of the default ingest.

**Caveats**
- 31 questions from one corpus of finance creators.
- The v2 labels were fixed after seeing results. I took the top 2 results from every chunker equally, so the fix shouldn't favour one chunker.
- Chunks that ranked 3rd to 5th were never checked, so a few answers may still be missing from the labels.

## Exp 3: `turns_v1` vs `pause_v1` on podcasts (25 Dec 2026, podcast set v1)

**Setup:** 27 podcast questions over the 3 human-annotated episodes (`bench/podcast_questions.jsonl`): 8 `qa`, 7 `number`, 6 `attribution`, 3 `fact`, 2 `explanation`, 1 `opinion`. Gold ranges were checked against the captions and the reference speaker turns. The set includes cases where the roles are reversed (a guest asks Nikhil a question), where the host's own claim is the answer, and where the asker's framing is wrong (Kumar Birla corrects "three or four times" to twice). Retrieval runs over all 29 videos, so the finance monologues and the 3-hour Nikhil episode `hBvInWQWpZ0` act as distractors. k = 5, budget 800 tokens. 1,786 new embeddings were paid for. Report: `bench/results/20261225-205805_chunkers.md`.

| chunker | hit@5 | MRR | recall@5 | MAP@5 | coverage@5 | tokens@5 | coverage@800 | chunks/answer |
|---|---|---|---|---|---|---|---|---|
| pause_v1 | 0.815 | 0.675 | 0.642 | 0.486 | 0.672 | 1111 | 0.562 | 1.85 |
| turns_v1 | **0.926** | **0.696** | **0.738** | **0.529** | **0.715** | **815** | **0.630** | 1.89 |

Paired bootstrap of `turns_v1` minus `pause_v1` (10,000 resamples, 95% interval):

| metric | diff | interval | wins / losses |
|---|---|---|---|
| hit@5 | +0.111 | [0.00, +0.26] | 3 / 0 |
| recall@5 | +0.096 | [-0.02, +0.23] | 6 / 4 |
| coverage@800 | +0.068 | [-0.07, +0.22] | 11 / 8 |
| MAP@5 | +0.043 | [-0.07, +0.17] | 9 / 7 |

By type, recall@5 (`pause_v1` → `turns_v1`): `qa` 0.33 → 0.47 (hit 0.63 → 0.88), `attribution` 0.83 → 0.92, `number` 0.64 → 0.71.

**Speaker purity** (computed by hand from the reference turns; not yet in the benchmark). For each `attribution` question, this is the share of the first relevant chunk's seconds that the named person actually spoke:

| question | named | pause_v1 | turns_v1 |
|---|---|---|---|
| Musk on AI values | Elon Musk | 0.81 | 0.81 |
| Nikhil's own Claude use | Nikhil Kamath | 0.87 | 0.90 |
| Why Badshah isn't dating | Badshah | 0.26 | 0.71 |
| Ranbir on meeting Alia | Ranbir Kapoor | 0.93 | 0.93 |
| Nikhil on Zerodha's interface | Nikhil Kamath | 0.38 | 0.52 |
| Nikhil's $5 trillion argument | Nikhil Kamath | 0.21 | 1.00 |
| **mean** | | **0.58** | **0.81** |

**Speaker purity from the pipeline** (rerun 25 Dec, `bench/results/20261225-220503_chunkers.md`). The benchmark now scores it: pyannote turns plus the verified names, every relevant chunk in the top 5, on the 19 questions that name a speaker. It's scored only where a relevant chunk was found: 17 questions for `pause_v1`, 18 for `turns_v1`.

| chunker | speaker purity | n |
|---|---|---|
| pause_v1 | 0.761 | 17 |
| turns_v1 | **0.852** | 18 |

On the 17 questions both chunkers score, the means are 0.761 and 0.851. The paired difference is +0.089 [-0.02, +0.21]; `turns_v1` is purer on 12 and less pure on 3. The biggest gains are on mixed stretches: Nikhil's $5 trillion argument (0.19 → 0.98), Badshah (0.28 → 0.81) and LeCun (0.68 → 0.98). The 3 losses all come from the question-binding rule: Nilekani (1.00 → 0.77, because Nikhil's 30-second question is bound to the start of the answer), Kumar Birla (0.79 → 0.56, a rapid back-and-forth) and Nirupa (0.98 → 0.95).

**What I read from it**
- **Chunk-level purity can't reach 1.0 with question binding, and that's fine as long as quotes come from turns.** A `turns_v1` chunk that holds the question and its answer is meant to mix two voices. What matters is that the answer step quotes at the turn level (`get_turns`, Phase 3) and never treats the whole chunk as one person's words. Phase 4 claims already require this.
- **`turns_v1` is better on every metric while returning 27% fewer tokens**, but with 27 questions only hit@5 approaches significance (its interval touches zero), so the overall result is a direction, not proof. `turns_v1` never misses a question that `pause_v1` gets: it gains 3 (Banga's machine-written code, Rehman's reply to Nikhil, Nikhil's answer to Ranbir) and loses none.
- **Purity is the bigger win for credibility.** With `pause_v1`, the chunk retrieved for "Nikhil's $5 trillion argument" is 79% Nikesh speaking, and the one for Badshah is 74% other people. Quoting from those chunks risks crediting words to the wrong person. `turns_v1` raises the mean purity from 0.58 to 0.81. Time-overlap metrics can't see this, so purity has to become a benchmark metric.
- **Reversed roles break `turns_v1`'s question binding.** When Badshah or Ranbir asks Nikhil something, `turns_v1` makes a 4-second chunk out of the question alone (535–539 s, 1892–1896 s). The answer goes into a separate chunk, because only the host's questions are bound to the answer that follows. The tiny question chunks then rank first because they read like the query (the Ranbir one ranks top for both questions about it). This is the exact case step 2f fixes: decide per turn whether something is a question, whoever asks it.
- **Questions that name a person get pulled to the narrator's intro.** In both misses, both chunkers' top result is the 18–49 s intro, because it is the chunk that names "Nikesh Arora". The episode's later answers (acquisitions at 3169 s, the long/short bet at 4837 s) lose to the intro and to finance distractors, and the long/short answer isn't even in the top 50. A speaker filter (search Nikesh's turns, then rank on the rest of the query) should fix this; that's Phase 3. Narrator chunks should probably be down-weighted too.
- **`qa` coverage@800 is low for both (0.36–0.38).** Gold covers the question and a long answer, and 800 tokens across 5 mixed results isn't enough. That's a job for `get_exchange` (expand a hit to its whole exchange) in Phase 3, not for the chunker.

**Decision (Yash, 25 Dec):** `turns_v1` wherever a video has speaker turns, falling back to `pause_v1` for videos without them. Re-check once 2f fixes the role-reversal case and purity is a benchmark metric.

**Caveats**
- 27 questions over 3 episodes, all from Nikhil Kamath's channels; I wrote them before seeing any results.
- Purity is computed on the first relevant chunk only, from the human reference turns rather than pyannote's.
- Gold ranges come from the caption line starts, so edges are approximate to about ±2 s; the 3 s minimum overlap absorbs most of that.

## Exp 4: why did `turns_v1` slip after Exp 3? (28 Dec 2026)

**Trigger:** Yash's run of 26 Dec 17:51 (`bench/results/20261226-175135_chunkers.md`), same 27
podcast questions, k = 5, budget 800:

| chunker | hit@5 | recall@5 | coverage@5 | coverage@800 | purity |
|---|---|---|---|---|---|
| pause_v1, Exp 3 | 0.815 | 0.642 | 0.672 | 0.562 | 0.761 |
| pause_v1, 26 Dec | 0.815 | 0.654 | 0.706 | 0.623 | 0.727 |
| turns_v1, Exp 3 | 0.926 | 0.738 | 0.715 | 0.630 | 0.852 |
| turns_v1, 26 Dec | 0.815 | 0.660 | 0.618 | 0.582 | 0.843 |

turns_v1 lost 4 questions (`pod_nilekani_commodity`, `pod_banga_mastercard_code`,
`pod_klrahul_relationship`, `pod_kamath_marriage_ranbir`) and gained 1
(`pod_rehman_regulation_reply`). By type it lost on `qa` (hit 0.875 -> 0.625), `number` and `fact`.

**Changes between the two runs:**
1. captions split at `>>` (cleaning rule 5): moves segment boundaries for both chunkers; pause_v1
   went *up* on coverage@800 (0.562 -> 0.623), so this alone doesn't explain a turns_v1 drop;
2. Exp 6 exchange rules (R2b nested turns, Q5 last sentence): change which runs are questions;
3. T3': turns_v1 takes its questions from the stored exchanges instead of the host rule. A
   stored question run has no length cap (the host rule capped it), so a long host preamble
   that ends in a question is glued to the answer's first run;
4. since then, new episodes ingested (gml71dXrRO0, O7O204wD82s, -HkBwSazZsM): more distractors,
   for both chunkers alike.

**Test (A/B on the same corpus, the same day):** A = turns_v1 as now (stored questions); B =
`ingest chunk --chunker turns_v1 --rechunk --turns-questions host` (the Exp 3 host rule). If B
recovers the 4 questions, T3' is the cause and the fix is in how stored questions group; if not,
the cause is the `>>` split or the gold ranges, and the 4 questions get a pooling audit.

### Result of the A/B (Yash's runs: `20261228-002004` A, `20261228-002033` B)

| turns_v1 | hit@5 | MRR | recall@5 | MAP@5 | coverage@5 | tokens@5 | coverage@800 | purity |
|---|---|---|---|---|---|---|---|---|
| A, stored questions | 0.815 | 0.698 | 0.660 | 0.526 | 0.618 | 820 | 0.582 | 0.843 |
| B, host rule | 0.815 | 0.678 | 0.660 | 0.507 | 0.618 | 772 | 0.582 | 0.843 |

pause_v1 unchanged in both (0.815 hit@5, 0.623 coverage@800, purity 0.727). A equals the 26 Dec
run exactly, so the 3 new episodes (868 new embeddings, not 0 as I wrongly expected) took no
top-5 spot from these questions.

**What this did and didn't test.** The stored exchanges come from the default **host labeler**,
which only finds host questions, almost the same set as the host rule. So A vs B could barely
differ: my test didn't isolate "anyone can ask" (T3' with the LLM labeler), which is what
matters for the reversed-roles question.

**Per question (top-5 ranks, from the JSON reports, Exp 3 -> now):**

| question | Exp 3 | now | what I see in the chunks |
|---|---|---|---|
| pod_banga_mastercard_code | 4 | 6 | same chunk span (1376-1435), no context; pushed just out of the top 5 |
| pod_klrahul_relationship | 3 | 6 | the 343-419 chunk is now split at 404 (342-404 + 404-419) |
| pod_kamath_marriage_ranbir | 1 | none | the Exp 3 "hit" was a 4 s chunk holding only Ranbir's question ("Will you get married though?"), not Nikhil's answer. Now that chunk carries the *previous* question as context, "Q (Nikhil Kamath): Does that change? ...", which is wrong: Ranbir asks, Nikhil answers, and the answer chunk (1896-1908) has no context |
| pod_rehman_regulation_reply | 5 | 2 | gained |
| pod_nilekani_commodity | 1 | 1 | unchanged for turns_v1 (it's in pause_v1's miss list) |

Not the `>>` split: rebuilding these episodes' turns_v1 chunks offline with and without rule 5
gives the same boundaries in all 4 gold ranges.

**Reading:** the slip is 3 marginal flips on 27 questions (one of them a hollow hit), the same
size as Exp 3's "win" (3 questions). Neither clears noise; the hit@5 lead in Exp 3 was fragile.
What holds: turns_v1 purity 0.84 vs 0.73 and about 25% fewer tokens at equal coverage@k.
The real defect found: under the host labeler, a guest's question gets no binding and can
inherit the previous host question as its context, which misattributes the question.

**Next test (C):** exchanges with the LLM labeler (anyone asks) on the 3 annotated episodes,
which rebuilds turns_v1, then bench. Their labels are cached from Exp 5/7, so it should cost
nothing. Restore with `speakers exchanges --labeler host`.

### Fresh baseline and test C (Yash's runs: `20261228-003453` baseline, `20261228-003504` C)

| turns_v1 | hit@5 | MRR | recall@5 | MAP@5 | coverage@5 | tokens@5 | coverage@800 | purity |
|---|---|---|---|---|---|---|---|---|
| fresh baseline (all chunks rebuilt) | 0.778 | 0.645 | 0.614 | 0.478 | 0.609 | 799 | 0.602 | 0.828 |
| C, LLM-labeler exchanges | 0.778 | 0.645 | 0.614 | 0.478 | 0.609 | 799 | 0.602 | 0.828 |

pause_v1 unchanged (0.815 / 0.623 / 0.727). C cost $0 (297 cached labels) and embedded 0 new
chunks, so its chunk texts were all seen before: the baseline was most likely already built
from LLM-labelled exchanges (left in the DB by Exp 7), which makes baseline = C. Inference; the
DB doesn't record which labeler built the stored exchanges. The 0.815 "A" state was partly
stale chunks and can't be rebuilt.

**Per question, Exp 3 -> A -> baseline / C:** new losses in the rebuilt state:
`pod_kamath_relationships_badshah` 2 -> 1 -> 42, `pod_nilekani_commodity` 1 -> 1 -> 15; gains:
`pod_arora_compute_hack` 4 -> 1, `pod_rehman_regulation_reply` 5 -> 1, `pod_klrahul` back to 3.

**What the chunks show** (rebuilt offline from Yash's exports, LLM labels from the exported
cache: 0 misses):
- **Tiny question-only chunks.** Host-mode turns_v1 makes 3-5 s chunks that hold just a question:
  "What do you think about relationships?" (Badshah, 535-539), "Will you get married though?"
  (Ranbir, 1892-1896). They score hollow hits on "how did X answer when Y asked ..." questions
  (the answer isn't in them) and act as hubs: the same 5 s chunk (5WOTYJKKits 1322-1326) is
  in the top 5 for three unrelated questions, and two tiny chunks from the new 5-person panel
  (-HkBwSazZsM 387-390, 422-431) now show up for KL Rahul's question.
- **Wrong context.** Ranbir's tiny question chunk carries "Q (Nikhil Kamath): Does that
  change? ..." (the previous host question), so the question is credited to the wrong exchange.
- **LLM labeler: fragmented exchanges.** In rapid back-and-forth it labels 5 questions in 25 s
  (525-549), so Nikhil's answer to Badshah is cut at "For" with no context on its second half.
- **The new episodes are full of tiny chunks** (turns_v1, chunks under 40 tokens): panel
  -HkBwSazZsM 298 of 564, O7O204wD82s 43 of 137, gml71dXrRO0 39 of 150, 5WOTYJKKits 15 of 63.
  The more such episodes, the more hubs: this, not T3' or `>>`, is why turns_v1 keeps sliding.

**Fix to test: `turns_v2` = turns_v1 + T7.** A chunk under 40 tokens joins the next chunk (no
hard gap, fits in max + 40 tokens), else the previous; it keeps the non-tiny chunk's context,
dropped if that context only repeats the tiny chunk's own question. Offline on the 6 diarized
episodes it leaves 0-1 chunks under 40 tokens (panel: 564 -> 328 chunks); Badshah's question now
sits with Nikhil's answer (535-593), and Ranbir's with Nikhil's "no intent ... married" (1892-1908),
no wrong context. turns_v1 stays as it was, so both can be benched side by side.

### Three-way result (Yash's run: `20261228-010737`, host-labelled exchanges)

| chunker | hit@5 | MRR | recall@5 | MAP@5 | coverage@5 | tokens@5 | coverage@800 | purity |
|---|---|---|---|---|---|---|---|---|
| pause_v1 | 0.815 | 0.674 | 0.654 | 0.511 | 0.706 | 1095 | 0.623 | 0.727 |
| turns_v1 | 0.815 | 0.675 | 0.636 | 0.489 | 0.610 | 794 | 0.574 | 0.845 |
| turns_v2 | 0.815 | 0.646 | 0.660 | 0.503 | 0.662 | 892 | 0.572 | 0.843 |

turns_v2: 1,622 chunks over 32 videos; 180 new embeddings. Paired bootstrap (20,000 resamples):
every difference's 95% interval spans zero (turns_v2 - turns_v1: MRR -0.029 [-0.105, +0.014],
recall +0.025 [-0.025, +0.080]). **No winner on retrieval.**

turns_v1 states measured so far: original A 0.815 / MRR 0.698 (stale chunks, not reproducible);
LLM-labelled exchanges 0.778 / 0.645; host-labelled (now) 0.815 / 0.675. So the stored exchanges
before C were LLM-labelled (left by Exp 7); noted for the standing labeler re-check.

Per question (first relevant rank; - = not in the top 50):

| question | pause_v1 | turns_v1 | turns_v2 |
|---|---|---|---|
| pod_nilekani_commodity | 10 | 1 | 1 |
| pod_banga_mastercard_code | 12 | 20 | 20 |
| pod_rehman_regulation_reply | 5 | 2 | 2 |
| pod_klrahul_relationship | 2 | 6 | 4 |
| pod_kamath_relationships_badshah | 1 | 1 | 37 |
| pod_birla_met_wife | 3 | 4 | 4 |
| pod_kamath_marriage_ranbir | 13 | - | 39 |
| pod_arora_compute_hack | 3 | 4 | 3 |
| pod_arora_agent_hijack | 2 | 1 | 1 |
| pod_kamath_zerodha_moat | 1 | 2 | 2 |
| pod_arora_india_model | 1 | 2 | 2 |
| pod_arora_acquisitions | 16 | - | - |

Missed by all three: banga_mastercard_code, arora_acquisitions, arora_long_short.

**Reading:**
- The 27-question set can't separate these chunkers: every chunker misses 5, different ones.
  Exp 3's turns_v1 "win" and the later "slip" were both inside this noise.
- turns_v2's one big loss, Badshah 1 -> 37, is the hollow hit going away: turns_v1's rank-1 chunk
  was the 3 s question alone; turns_v2 puts the question with Nikhil's answer (535-593), which
  then competes with a whole episode about relationships. The answer was never being found.
- Banga (rank 20 for both turns chunkers) is dilution, not chunking: the answer chunk does hold
  "more than half our code was being written through machines", but as one line in 240 tokens
  about jobs in the developing world. A keyword leg (BM25 on "MasterCard", "code") in Phase 3
  retrieval is the fix, not a chunker.
- Reversed-role questions ("how did X answer when Y asked") are weak for every chunker. The
  Phase 3 agent's `get_exchange` (find the question, read the answer stored next to it) is the
  natural route, rather than hoping one chunk embeds both.
- What turns_v2 settles without the benchmark: no question chunk carries another exchange's
  question as context (a misattribution an agent could quote), no hub chunks (the panel alone
  had 298 of them), 11% fewer chunks than turns_v1, same speaker purity (0.843 vs 0.845).

**Proposed decision (Yash to confirm):** turns_v2 becomes the diarized-video default
(attribution correctness, retrieval tie); turns_v1 stays buildable for comparison. Next on the
benchmark side: grow the podcast set with questions from the new episodes (panel, Vinod Khosla,
batteries), with qa gold ranges marking where the answer starts, so a question-only chunk can't
score a hit.

**Decided (Yash, 28 Dec): turns_v2 is the diarized default** (`chunking.preferred.DIARIZED_CHUNKER`);
diarizing, naming and `speakers exchanges` rebuild turns_v2. turns_v1 stays buildable.

## Exp 5: 22 new questions on the 3 new episodes (28 Dec 2026)

**Set:** `podcast_questions` v2 block, 22 questions on gml71dXrRO0 (batteries, 7), O7O204wD82s
(Vinod Khosla, 7), -HkBwSazZsM (5-person panel, auto captions, 8). Drafted by Claude from the
exports, ranges checked and corrected by Yash (3 fixed). Gold starts where the answer starts.
All chunkers rebuilt just before the run (turns_v1 and turns_v2 `--rechunk`).

**Result (Yash's run: `20261228-090830`, k = 5, budget 800):**

| chunker | hit@5 | MRR | recall@5 | MAP@5 | coverage@5 | tokens@5 | coverage@800 | purity |
|---|---|---|---|---|---|---|---|---|
| pause_v1 | 0.818 | 0.659 | 0.773 | 0.596 | 0.798 | 1183 | 0.639 | 0.698 |
| turns_v1 | 0.818 | 0.607 | 0.705 | 0.494 | 0.738 | 635 | 0.760 | 0.809 |
| turns_v2 | 0.818 | 0.655 | 0.705 | 0.538 | 0.729 | 754 | 0.751 | 0.799 |

Paired bootstrap (22 questions, 20,000 resamples, 95% CI; computed by Claude from the JSON):

| metric | turns_v2 - pause_v1 | turns_v2 - turns_v1 | turns_v1 - pause_v1 |
|---|---|---|---|
| MRR | -0.004 [-0.155, +0.158] | **+0.048 [+0.011, +0.101]** | -0.052 [-0.207, +0.112] |
| recall@5 | -0.068 [-0.227, +0.091] | 0.000 | -0.068 [-0.227, +0.091] |
| coverage@800 | +0.112 [-0.051, +0.291] | -0.009 [-0.028, +0.001] | +0.121 [-0.041, +0.300] |

Questions that differ or miss (first relevant rank; - = not in the top 50):

| question | type | pause_v1 | turns_v1 | turns_v2 |
|---|---|---|---|---|
| pod_mayya_altman_prepper | attribution | - | 1 | 1 |
| pod_khosla_sovereign_ai | attribution | 4 | 1 | 1 |
| pod_khosla_billion_ten | fact | 2 | 2 | 1 |
| pod_mayya_india_disrupted | qa | 45 | 36 | 14 |
| pod_khosla_it_services | qa | 18 | - | - |
| pod_khosla_ai_tutor | explanation | 6 | 7 | 6 |
| pod_mayya_transformer | explanation | 4 | 7 | 6 |
| pod_bedi_dailyhunt | attribution | 2 | 5 | 3 |
| pod_kamath_hydroponic | number | 1 | 3 | 2 |
| pod_rath_lfp_fires / nickel_cycles | number | 1 / 1 | 3 / 3 | 3 / 2 |
| pod_khosla_sceptic | qa | 4 | 3 | 3 |
| pod_tang_sodium_cars | qa | 1 | 2 | 2 |

**Reading:**
- **First significant result: turns_v2 beats turns_v1 on MRR** (+0.048, CI clear of zero), same
  recall. It supports the Exp 4 decision on retrieval too, not only on attribution.
- turns_v2 vs pause_v1: still a tie on hit@5 and MRR. The turn chunkers reach the same hits
  with about 36% fewer tokens (754 vs 1183) and better coverage@800 (+0.11, CI just crosses 0),
  and purity 0.80 vs 0.70.
- **Both qa misses are a context gap, not a boundary problem.** The answer chunks are right
  (rebuilt offline): "What do you suspect? Will they? Will the incumbents transform? Today, I
  see them adjusting incrementally ..." and "from the Indian context what you think will get
  disrupted first ... software engineers ...". Neither says "IT services" or "AI": the topic
  sits in the host's setup a run earlier, or only in the chapter title ("Will India's IT Sector
  Survive the AI Shift?"). pause_v1 finds the first one at 18 only because its overlap drags
  some setup in.
- Next lever: put the chunk's chapter title (`transcript_chunks.topics`, already stored) into
  the embedded text (contextual retrieval), for every chunker alike. Proposed as Exp 6.

## Exp 6: chapter titles at index time vs query time (28 Dec 2026)

**Why:** Exp 5's two qa misses had the right answer chunks, but the topic ("IT services", "AI")
lived only in the host's setup or the chapter title. Chapter titles are already stored on every
chunk (`transcript_chunks.topics`).

**Design (discussed with Yash):** not a chunker variant. Two retrieval variants on the same
turns_v2 chunks, benchmarked side by side:
- `turns_v2@topics` (index time): embed "chapter titles / context / text". Joint vector: the
  topic and the content match together.
- `turns_v2@chapter0.2` (query time): chunk vectors unchanged; each distinct chapter title gets a
  vector; score = cos(q, chunk) + 0.2 * best cos(q, chunk's chapters); no chapter = no bonus.
  Tunable without re-embedding; titles can be clickbait and can be down-weighted.
- The weight 0.2 is fixed in advance. A sweep (0.1, 0.3) is reported only as a sensitivity check:
  tuning w on 49 questions would fit the benchmark.
- Neither fixes context that's only in the host's setup a turn earlier; only extending `context`
  at index time could.
- Videos without chapters fall back to plain chunks in both.

Both score in memory with exact cosine; nothing new is stored on the chunks. If one wins, its
production home is the indexing step (an embedding recipe) or the retriever, not a chunker.

### Result (Yash's runs: `20261228-094123`, sensitivity `20261228-094221`; 49 questions)

| variant | hit@5 | MRR | recall@5 | MAP@5 | coverage@5 | tokens@5 | coverage@800 | purity |
|---|---|---|---|---|---|---|---|---|
| pause_v1 | 0.816 | 0.667 | 0.707 | 0.549 | 0.747 | 1135 | 0.630 | 0.712 |
| turns_v2 | 0.816 | 0.650 | 0.680 | 0.519 | 0.692 | 830 | 0.652 | 0.820 |
| turns_v2@topics | 0.796 | 0.624 | 0.687 | 0.504 | 0.693 | 835 | 0.661 | 0.827 |
| turns_v2@chapter0.2 | 0.796 | 0.652 | 0.677 | 0.530 | 0.686 | 862 | 0.686 | 0.819 |
| turns_v2@chapter0.1 (sensitivity) | 0.816 | 0.674 | 0.687 | 0.546 | 0.694 | 850 | 0.669 | 0.820 |
| turns_v2@chapter0.3 (sensitivity) | 0.796 | 0.649 | 0.677 | 0.534 | 0.686 | 857 | 0.686 | 0.819 |

1,776 new embeddings (the @topics texts). Paired bootstrap against turns_v2 (95% CI):
@topics hit -0.020 [-0.102, +0.041], MRR -0.026 [-0.110, +0.057]; @chapter0.2 hit -0.020
[-0.061, 0.000], MRR +0.002 [-0.041, +0.045], coverage@800 +0.034 [-0.032, +0.101]. No winner.

Ranks that moved (turns_v2 -> @topics -> @chapter0.2; - = not in the top 50):

| question | turns_v2 | @topics | @chapter0.2 |
|---|---|---|---|
| pod_khosla_it_services | - | **1** | 42 |
| pod_kamath_marriage_ranbir | 39 | **7** | 28 |
| pod_arora_long_short | - | 30 | - |
| pod_bedi_dailyhunt | 3 | 25 | 8 |
| pod_khosla_ai_tutor | 6 | 19 | 6 |
| pod_khosla_billion_ten | 1 | 5 | 1 |
| pod_mayya_nvidia | 1 | 5 | 2 |
| pod_mayya_altman_prepper | 1 | 4 | 2 |
| pod_rath_nickel_cycles | 2 | 4 | 2 |
| pod_kamath_relationships_badshah | 37 | 33 | 42 |
| pod_mayya_india_disrupted | 14 | 15 | 14 |

**Reading:**
- **@topics does what it was built for and breaks other things.** It is the only variant that
  finds the IT-services answer (- -> 1) and lifts Ranbir (39 -> 7): the joint vector works when
  the chapter title names the chunk's topic. But where a chapter is broader than the chunk, the
  title pulls the vector toward the chapter's theme and specific facts sink (Dailyhunt 3 -> 25,
  the AI tutor 6 -> 19, billion-dollar company 1 -> 5). Net: a wash.
- **@chapter fusion behaves as predicted:** it lifts every chunk of a matching chapter alike, so
  it can't pick the IT-services chunk out of its chapter (42), and costs a little elsewhere. The
  0.1 / 0.2 / 0.3 sweep moves nothing outside noise.
- **Decision: neither is adopted; turns_v2 stays plain.** The chapter signal is real but must
  not replace the plain vector.
- **For Phase 3:** use the two as separate legs, not one vector: plain dense + topic dense (+
  BM25 for one-line facts like Banga's "MasterCard") fused by rank (RRF), then a reranker that
  reads chapter title + chunk. @topics then adds the IT-services answer to the candidates
  without pushing Dailyhunt out. India-disrupted (14 in every variant) and Badshah (33-44) are
  untouched by chapters; they're for the agent (`get_exchange`) and the reranker.
- Benchmark size: 49 questions now give CIs of about +/-0.05 on MRR between related variants;
  still too wide for small effects.

