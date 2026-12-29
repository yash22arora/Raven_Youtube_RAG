#!/usr/bin/env bash
# Check that a machine is ready for Raven. Prints ok/MISSING per item; never prints secrets.
set -uo pipefail
cd "$(git rev-parse --show-toplevel)"

say() { printf '%-28s %s\n' "$1" "$2"; }
for tool in docker uv ffmpeg deno; do
  if command -v "$tool" >/dev/null 2>&1; then say "$tool" ok; else say "$tool" MISSING; fi
done
if docker ps --format '{{.Names}}' 2>/dev/null | grep -qx raven-db; then say "raven-db container" ok
else say "raven-db container" "MISSING (docker compose up -d --wait)"; fi
for key in YOUTUBE_API_KEY OPENAI_API_KEY HF_TOKEN; do
  if grep -Eq "^${key}=.+" .env 2>/dev/null; then say "$key" set; else say "$key" "MISSING in .env"; fi
done
if uv run python -c "import pyannote.audio, soundfile" >/dev/null 2>&1; then say "diarize extra" ok
else say "diarize extra" "not installed (uv sync --extra diarize)"; fi
uv run raven doctor
