---
name: raven-chunk-benchmark
description: Run and interpret Raven's chunking benchmark (golden time-range questions, recall/MRR/MAP/coverage metrics), audit the golden set, and log results in docs/experiments/chunking.md. Use when a chunker is added or changed, or the golden set changes.
---

# Raven chunking benchmark

## Steps

1. Make sure every chunker to compare has chunks: `uv run raven ingest chunk --chunker NAME`.
   Podcast set: `bench/podcast_questions.jsonl`. Questions with a `speaker` also get
   **speaker purity** (share of the speech in the relevant top-k chunks spoken by that person,
   from the named diarization turns); it shows as the last column of the main table.
2. Run: `scripts/run.sh` (= `uv run raven bench chunkers`; options pass through, e.g.
   `--chunker pause_v1 --chunker turns_v1 --k 5 --budget 800`).
   A chunk with a `context` (`turns_v1`) is embedded as `context + blank line + text`; `text`
   stays the quote, and token counts / budgets count `text` only.
   Embeddings are cached; a re-run on the same chunks and questions costs nothing.
3. Read the table printed, plus `bench/results/<timestamp>_chunkers.md` / `.json`.
4. **Audit before trusting it:** read every chunk ranked 1st-2nd by any chunker that the gold
   marks wrong (`references/golden-set.md`, "Pooling audit"). Fix missed answer ranges in
   `bench/chunking_questions.jsonl`, re-run.
5. Compare chunkers with a paired bootstrap on per-question scores (`references/metrics.md`);
   only call a winner when the 95% interval of the difference clears zero.
6. Log it in `docs/experiments/chunking.md` as the next "Exp N" (setup, table, by-type table,
   bootstrap, what I read from it, decision, caveats). Log only runs Yash ran himself.

## Fair comparison

Chunkers make different-sized chunks, so `hit@k`/`MRR` flatter small chunks and `coverage@k`
flatters big ones. The headline metrics are **coverage@budget** (same token budget for all) and
**recall@k** (all relevant chunks, not just the best one).

## Current state

Golden set v2: 31 questions, 52 ranges, 23 videos (finance monologues). Winner: `pause_v1`
(Exp 2). The turn-aware chunker (`turns_v1`, Phase 2e) is built; it needs diarized, named videos
and new podcast questions (who said what, question + answer) before it can be compared.
