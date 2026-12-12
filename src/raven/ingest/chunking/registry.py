"""Build a chunker from its name, with the project's default settings.

The CLI and the Phase 1 benchmark both go through here so "time_window_v1" always means the
same parameters. Change a default => bump the version in the chunker's `name`.
"""

from raven.ingest.chunking import Chunker, PauseChunker, SemanticChunker, TimeWindowChunker
from raven.ingest.chunking.semantic import Embedder
from raven.ingest.types import TokenCounter, tiktoken_count

CHUNKER_NAMES = ("time_window_v1", "pause_v1", "semantic_v1")


def make_chunker(
    name: str,
    embed: Embedder | None = None,
    count_tokens: TokenCounter = tiktoken_count,
) -> Chunker:
    if name == "time_window_v1":
        return TimeWindowChunker(window_seconds=60, overlap_seconds=15, count_tokens=count_tokens)
    if name == "pause_v1":
        return PauseChunker(
            max_tokens=250,
            pause_seconds=1.0,
            hard_gap_seconds=8.0,
            overlap_segments=1,
            count_tokens=count_tokens,
        )
    if name == "semantic_v1":
        if embed is None:
            raise ValueError("semantic_v1 needs an embed function")
        return SemanticChunker(
            embed=embed,
            buffer=1,
            breakpoint_percentile=90,
            max_tokens=300,
            count_tokens=count_tokens,
        )
    raise ValueError(f"unknown chunker {name!r}; valid names: {', '.join(CHUNKER_NAMES)}")
