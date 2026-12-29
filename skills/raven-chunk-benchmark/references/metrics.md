# Metrics (src/raven/bench/metrics.py)

| Metric | Meaning |
|---|---|
| hit@k | any relevant chunk in the top k |
| MRR | 1 / rank of the first relevant chunk (looks past k) |
| recall@k | relevant chunks in top k / all relevant chunks in the pool |
| MAP@k | average precision, normalised by min(R, k) |
| coverage@k | share of gold seconds covered by the top k (union, no double counting) |
| tokens@k | tokens returned in the top k |
| coverage@budget | gold seconds covered by the top chunks that fit in the token budget (default 800): **the fair one** |
| chunks/answer | relevant chunks per question: how much a chunker splits answers |

Exact search (index scans off) so results don't depend on HNSW recall.

## Paired bootstrap

For chunkers A and B, take per-question differences d_i = score_A - score_B, resample the
questions with replacement 10,000 times, take the 2.5th and 97.5th percentiles of mean(d).
Interval clear of zero = a real difference. With ~30 questions, gaps under ~0.1 usually aren't.
