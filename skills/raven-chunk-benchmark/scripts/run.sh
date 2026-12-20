#!/usr/bin/env bash
# Run the chunking benchmark. Extra arguments pass through to `raven bench chunkers`.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
uv run raven bench chunkers "$@"
ls -t bench/results/*_chunkers.md | head -1
