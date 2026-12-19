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
