# Raven

Ask an investment question and get an answer built only from the latest discussions of the finance YouTube creators you follow. Every claim links to the exact video and timestamp, and disagreements between creators are shown side by side instead of averaged into one opinion.

> Personal research tool. Not investment advice. Answers are limited to what the selected creators said.


Overview of the whole pipeline: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md). Where work stands and what's next: [`docs/NEXT.md`](docs/NEXT.md).

## Status

Phase 0 (scaffold) done. Phase 1 (ingestion + chunking) plumbing is built; the cleaning and chunking functions are Yash's to write, see [docs/guides/phase-1.md](docs/guides/phase-1.md). See [docs/PLAN.md](docs/PLAN.md) for the roadmap and design decisions.

## Quickstart

Needs Docker Desktop and [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env      # fill in keys when a phase needs them
make install              # Python deps
make up                   # Postgres 17 + pgvector on localhost:5433
make migrate              # create the schema
make test                 # full test suite
make doctor               # sanity check
make api                  # http://localhost:8000/health
```

## Phase 1 commands

Needs `YOUTUBE_API_KEY` in `.env` (and `OPENAI_API_KEY` for the semantic chunker). Run transcript
fetching from a home connection: YouTube blocks most cloud IPs.

```bash
uv run raven channels add @handle        # also: channels list, channels disable @handle
uv run raven ingest discover             # new videos (Shorts skipped)
uv run raven ingest transcripts --limit 10
uv run raven ingest chunk --chunker time_window_v1   # or pause_v1, semantic_v1; --rechunk
uv run raven ingest stats
uv run raven chunks show VIDEO_ID --chunker time_window_v1
uv run raven ingest export-transcripts data/raw
```

### Chapters

Creators' chapter lists (`12:30 NVIDIA valuation`) in the video descriptions become chunk topics.
No YouTube calls: the descriptions are already stored. Needs the `0003` and `0004` migrations.
Videos whose description has no list but that show chapters on YouTube (its automatic chapters)
are read with yt-dlp, one request per video; `ingest transcripts` does it as it goes, or run
`--fetch-missing` later. It stops on a block, like transcripts.

```bash
uv run alembic upgrade head
uv run raven ingest chapters --show      # all videos; or --video VIDEO_ID (repeatable)
uv run raven ingest chapters --fetch-missing --show   # also ask YouTube for the missing ones
```

## Speakers (Phase 2)

Who speaks when, found locally with pyannote from the video's audio (the YouTube captions stay
the text). Voices are anonymous (`SPEAKER_00`) until named (from a human-annotated reference for now);
`chunks.speakers` only lists named people. Needs the `0005` and `0006` migrations. Full guide: [docs/guides/phase-2.md](docs/guides/phase-2.md).

Setup, once, on the Mac: `brew install ffmpeg deno`, `uv sync --extra diarize`, create a Hugging
Face token, accept the terms of `pyannote/speaker-diarization-community-1`, put `HF_TOKEN` in `.env`.

```bash
uv run raven channels add @handle
uv run raven ingest discover
uv run raven ingest transcripts
uv run raven speakers fetch-audio --limit 3     # 48 kbps mono mp3 to data/audio/ (stops on a YouTube block)
uv run raven speakers diarize                   # turns + voice embeddings; tags chunks; --redo, --delete-audio
uv run raven speakers show                      # labels, speaking time, names
uv run raven speakers name --from-reference bench/diarization/VIDEO_ID.json   # names + voice profiles
uv run raven bench diarization                  # DER / coverage / purity vs the human references
uv run raven speakers exchanges --show          # who asked what, who answered (rebuilds them)
uv run raven speakers profiles                  # voice profile consistency
uv run raven speakers eval-questions --labeler llm   # question turns vs the annotated episodes (2f)
uv run raven speakers rebuild-profiles          # recompute profiles (narrators get none)
uv run raven ingest chunk                       # auto: turns_v1 where diarized, else pause_v1 (diarize/name build turns_v1 themselves)
```

## Chunking benchmark

Compares chunkers on the same golden questions. Each question's answer is a time range in a
video, so a chunk counts as relevant when it covers part of that range, whatever chunker made it.
Reported: hit@k and MRR (best case), recall@k and MAP@k (every relevant chunk), coverage of the
answer, and coverage@budget (same token budget per chunker, the fair comparison).

```bash
# add questions to bench/chunking_questions.jsonl (format: src/raven/bench/questions.py)
uv run raven bench chunkers [--k 5] [--budget 800] [--chunker semantic_v2 ...]
```

Missing chunk embeddings are generated (and cached) on the way; reports go to `bench/results/`.

## Layout

```
src/raven/        application code (config, db, models, api, cli)
migrations/       Alembic migrations (source of truth for the schema)
tests/unit/       pure-Python tests, no DB
tests/integration real Postgres + pgvector tests (`make up` first)
tests/fixtures/   recorded / synthetic transcripts, so tests never call YouTube
docs/             plan, phase guides, experiment logs
```
