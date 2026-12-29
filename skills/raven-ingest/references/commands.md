# Ingestion commands and options

Run `uv run raven <group> <command> --help` for the authoritative list.

| Command | Options | Notes |
|---|---|---|
| `channels add HANDLE...` | | `@handle` or `UC...` channel id |
| `channels list` | | |
| `channels disable HANDLE` | | stops discovery for it; data stays |
| `ingest discover` | `--max-videos 50`, `--channel NAME_OR_ID` | pages the uploads playlist past Shorts (< 180 s skipped); scans at most 500 uploads |
| `ingest transcripts` | `--limit N`, `--retry-failed`, `--chapters/--no-chapters` (on) | language order: manual EN, auto EN, manual HI, auto HI; chapters fetched only when the description has none |
| `ingest chunk` | `--chunker auto\|NAME` (default `auto`), `--rechunk` | `auto`: `turns_v1` for diarized videos, `pause_v1` for the rest (Exp 3). Named: `time_window_v1`, `pause_v1`, `semantic_v1`, `semantic_v2`, `turns_v1` (speaker-aware; without diarization it is plain pause rules) |
| `ingest chapters` | `--video ID` (repeatable), `--show`, `--fetch-missing`, `--delay 2.0` | re-tags every chunk's `topics`; `--show` prints chapters with their source |
| `ingest stats` | | per channel: transcript statuses, chunks per chunker |
| `ingest export-transcripts OUT_DIR` | | one JSON per video (segments, title, channel, published_at, duration, description, chapters) |
| `chunks show VIDEO_ID --chunker NAME` | `--limit 20` | eyeball chunk boundaries |

Transcript statuses: `pending`, `fetched`, `unavailable` (no captions), `failed` (retry with `--retry-failed`).
