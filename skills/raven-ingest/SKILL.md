---
name: raven-ingest
description: Run Raven's Phase 1 ingestion: add YouTube channels, discover long videos, fetch captions (and YouTube chapters), chunk (turns_v2 where diarized, else pause_v1), attach chapter topics, check stats. Use when adding channels or videos to the corpus, or refreshing it.
---

# Raven ingestion

Order matters; every step is idempotent and commits per video, so re-running is safe.

## Steps

```bash
uv run raven channels add @handle [@handle2 ...]       # 1. register channels (handle or UC... id)
uv run raven ingest discover --max-videos 20           # 2. newest LONG videos per channel (Shorts skipped)
uv run raven ingest transcripts --limit 10             # 3. captions + YouTube chapters (yt-dlp) for new videos
uv run raven ingest chunk                              # 4. chunk: auto = turns_v2 where diarized, else pause_v1
uv run raven ingest chapters --fetch-missing --show    # 5. chapters -> chunk topics (asks YouTube for missing ones)
uv run raven ingest stats                              # 6. check counts per channel and chunker
uv run raven brief build --missing                     # 7. cited summary + suggested questions (costs OpenAI)
```

Step 7 runs **last**, after diarizing and naming (`raven-speakers`) for podcasts: a brief credits
people by name, and renaming a voice makes its brief stale (rebuilt by the next `--missing`).
About $0.02-0.05 an episode with pre-answering; `--max-cost` caps a run (default $1). Check one
with `uv run raven brief show --video ID`. `--no-preanswer` skips asking each suggested question
once (cheaper, but a suggestion may then lead to "not discussed").

`scripts/ingest_channel.sh @handle [max_videos]` runs 1-6 for one channel with small, safe limits.

## Rules that matter

- **Run from a home connection.** Cloud/VPN IPs are blocked by YouTube.
- **A block stops the run (exit code 2)** and leaves videos `pending`. Do not retry in a loop and
  do not work around the block (no proxies). Wait, then re-run with a smaller `--limit`.
- Keep batches small (`--limit 10`); YouTube flagged this IP before.
- `ingest chunk` for a semantic chunker costs OpenAI embeddings (cached in `embedding_cache`);
  pause/time-window chunkers are free. Use `--rechunk` only to replace existing chunks.
- Cleaning splits caption lines at `>>` speaker changes (auto captions). After a cleaning change,
  re-chunk (`ingest chunk --rechunk`, plus `--chunker pause_v1 --rechunk` for the benchmark).
- Chunkers: `time_window_v1`, `pause_v1` (default without diarization), `semantic_v1`,
  `semantic_v2`, `turns_v1`, `turns_v2` (default for diarized videos; Exp 4: turns_v1 + tiny
  chunks join a neighbour). `--chunker auto` (the default) picks per video; diarizing a video
  creates its `turns_v2` chunks on its own.
- **`turns_v1` / `turns_v2` follow who is speaking** and needs a diarization (`raven-speakers`; name the
  voices first so headers carry names). A video without one falls back to plain pause rules
  (no overlap). Videos that already have `turns_v2` chunks are skipped: after diarizing or naming,
  re-run with `--rechunk`. Later parts of a long answer get `context` = `Q (asker): question`,
  which is embedded with the chunk but never shown or quoted.
- **Briefs** (`raven.briefs`): sections = chapters, else ~8-minute windows; teaser lines are left
  out; every summary point goes through the citation validator; suggested questions are kept
  only if the agent answers them. A brief is stored with an inputs hash (lines + names + prompt
  version + model): `brief build --missing` rebuilds missing and stale ones only.
- Chapter priority: description first, then YouTube's own chapters (`chapters_source`:
  description / youtube / none / NULL = not asked yet).

## Good output

- transcripts: `fetched=N unavailable=N failed=N`
- chapters: `youtube: checked=N found=N none=N failed=N` then
  `videos=N with_chapters=N chunks_tagged=N (description=N youtube=N)`
- stats: per channel `videos=N {'fetched': ...}` and chunks per chunker

Details, all options and troubleshooting: `references/commands.md`, `references/troubleshooting.md`.
