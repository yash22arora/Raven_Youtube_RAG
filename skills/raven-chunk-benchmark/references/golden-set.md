# Golden set format and how to build it

File: `bench/chunking_questions.jsonl`, one JSON object per line; lines starting with `//` are comments.

```json
{"id": "nvda_fair_value", "question": "...", "answer": "...", "type": "number",
 "gold": [{"video_id": "5fdzDBvMvRs", "start": 405.6, "end": 437.0}], "notes": "optional"}
```

- `type`: fact, number, opinion, explanation, comparison, and for podcasts `attribution`
  ("what did <person> say about X": gold covers only that person's own words) and `qa`
  ("how did <person> answer when <asker> asked about X": gold covers the question and the answer).
- `speaker` (optional): the person whose own words answer the question. Set it on
  `attribution` questions and on any question that names who said it; leave it off `qa`
  (its gold includes the asker). Must match the person's name in the `people` table.
- Podcast questions live in `bench/podcast_questions.jsonl` (run with `--questions`).
- `gold`: **time ranges in the raw captions**, not chunk ids, so every chunker is judged the same.
  Several ranges = the answer appears in several places (several videos too).
- A chunk is relevant when it overlaps any range by >= 3 s (or the whole range if shorter).

## Building questions

1. Read transcripts (`raven ingest export-transcripts data/raw`) with wide context, not just the
   lines that match a keyword.
2. Set each range from the raw caption lines around the answer: start at the first line that
   answers, end at the last.
3. Search the whole corpus for each answer's key terms and paraphrases; add every place that
   answers it.

## Pooling audit (after every first run)

Key-term search misses answers worded differently. After a run, read every chunk any chunker
ranked 1st or 2nd that the gold marks not relevant. If it answers the question, add its range.
v1 -> v2 found 14 of 31 questions with missing ranges. Note the audit in the experiment log.
