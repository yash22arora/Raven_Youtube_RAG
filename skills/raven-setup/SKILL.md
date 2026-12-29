---
name: raven-setup
description: Set up or check a Raven dev machine (Postgres+pgvector in Docker, uv deps, .env keys, migrations, ffmpeg/deno for yt-dlp, Hugging Face for pyannote). Use before any other Raven skill on a new machine, or when a command fails with a connection, import or migration error.
---

# Raven setup

Everything runs on Yash's Mac. YouTube blocks cloud IPs, so ingestion is laptop-only.

## Steps

1. **Postgres + pgvector** (Docker, container `raven-db`, port **5433**, user/db `raven`):
   `docker compose up -d --wait`
2. **Python deps:** `uv sync` (add `--extra diarize` for Phase 2 speakers: pyannote, torch, soundfile).
3. **Keys:** `cp .env.example .env` and fill in `YOUTUBE_API_KEY`, `OPENAI_API_KEY`, `HF_TOKEN`.
   Never print `.env` or echo keys; only check that they are set (`scripts/check.sh` does).
4. **Migrations:** `uv run alembic upgrade head`
5. **System tools** (yt-dlp needs them for audio and YouTube pages): `brew install ffmpeg deno`
6. **Hugging Face** (only for `raven speakers diarize`): create a read token at
   huggingface.co/settings/tokens, accept the terms at
   huggingface.co/pyannote/speaker-diarization-community-1, put the token in `.env` as `HF_TOKEN`.
7. **Check:** `scripts/check.sh` (runs `raven doctor` and checks tools and keys).

## Good output

`raven doctor` reports the database reachable, pgvector installed and the migration at head;
`check.sh` prints `ok` for every line it checks.

## When it fails

| Symptom | Fix |
|---|---|
| connection refused on 5433 | `docker compose up -d --wait`; is Docker Desktop running? |
| `alembic` says target database is not up to date | `uv run alembic upgrade head` |
| `ModuleNotFoundError: pyannote` | `uv sync --extra diarize` |
| pyannote 401/403 from Hugging Face | token missing in `.env`, or model terms not accepted |
| yt-dlp: "ffmpeg not found" / JS runtime errors | `brew install ffmpeg deno` |

Test database (`raven_test`) is created by `docker/initdb/01-create-test-db.sql` on first start;
tests downgrade/upgrade it themselves.
