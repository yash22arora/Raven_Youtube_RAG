#!/usr/bin/env bash
# Name a diarized video's speakers from a human reference, show them, score the diarization.
# Usage: name_from_reference.sh bench/diarization/VIDEO_ID.json [extra args for `speakers name`]
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
[ $# -ge 1 ] || { echo "usage: name_from_reference.sh REFERENCE.json [--merge-gap 1.0]" >&2; exit 1; }
file="$1"; shift
video_id="$(uv run python -c "import sys; from raven.speakers.reference import load_reference; print(load_reference(sys.argv[1]).video_id)" "$file")"

uv run raven speakers name --from-reference "$file" "$@"
uv run raven speakers show --video "$video_id"
uv run raven bench diarization --reference-dir "$(dirname "$file")"
