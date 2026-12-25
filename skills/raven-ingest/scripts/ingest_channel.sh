#!/usr/bin/env bash
# Ingest one channel end to end with small limits. Usage: ingest_channel.sh @handle [max_videos]
# Stops at the first non-zero exit (a YouTube block exits 2: wait and re-run later).
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
handle="${1:?usage: ingest_channel.sh @handle [max_videos]}"
max="${2:-10}"

uv run raven channels add "$handle"
uv run raven ingest discover --max-videos "$max"   # all channels: Data API only, no IP risk
uv run raven ingest transcripts --limit "$max"
uv run raven ingest chunk   # auto: turns_v1 where diarized, else pause_v1
uv run raven ingest chapters --fetch-missing
uv run raven ingest stats
