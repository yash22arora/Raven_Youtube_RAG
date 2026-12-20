#!/usr/bin/env bash
# Audio -> diarization -> speakers for the given YouTube video ids. Usage: diarize_video.sh ID [ID...]
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
[ $# -ge 1 ] || { echo "usage: diarize_video.sh VIDEO_ID [VIDEO_ID...]" >&2; exit 1; }
args=()
for id in "$@"; do args+=(--video "$id"); done

uv run raven speakers fetch-audio "${args[@]}"
time uv run raven speakers diarize "${args[@]}"
uv run raven speakers show "${args[@]}"
