#!/usr/bin/env bash
# Audio -> diarization -> speakers for the given YouTube video ids. Usage: diarize_video.sh ID [ID...]
# Exits 1 and prints the error when an audio download fails (`raven` itself exits 0 in that case).
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
[ $# -ge 1 ] || { echo "usage: diarize_video.sh VIDEO_ID [VIDEO_ID...]" >&2; exit 1; }
args=()
for id in "$@"; do args+=(--video "$id"); done

log=$(mktemp)
trap 'rm -f "$log"' EXIT

# Fail loudly: repeat the per-video errors and stop before diarizing without audio.
check_audio() {  # $1 = pattern that means "audio is missing" in the summary line
    if grep -Eq "$1" "$log"; then
        echo >&2
        echo "ERROR: audio download failed, nothing was diarized for the missing video(s):" >&2
        grep -E 'no audio for' "$log" >&2 || grep -E '^ERROR' "$log" >&2 || true
        echo "Retry later (see raven-speakers: stop on a YouTube block) or save the file as data/audio/VIDEO_ID.mp3." >&2
        exit 1
    fi
}

uv run raven speakers fetch-audio "${args[@]}" 2>&1 | tee "$log"
check_audio 'failed=[1-9]'
time uv run --extra diarize raven speakers diarize "${args[@]}" 2>&1 | tee "$log"
check_audio 'missing_audio=[1-9]'
uv run raven speakers show "${args[@]}"
