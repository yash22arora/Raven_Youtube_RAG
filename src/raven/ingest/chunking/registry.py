"""Build a chunker from its name, with the project's default settings.

The CLI and the Phase 1 benchmark both go through here so "time_window_v1" always means the
same parameters. Change a default => bump the version in the chunker's `name`.
"""

from raven.ingest.chunking import Chunker, PauseChunker, SemanticChunker, TimeWindowChunker
from raven.ingest.chunking.semantic import Embedder
from raven.ingest.chunking.turns import TurnsChunker
from raven.ingest.types import TokenCounter, tiktoken_count

# v1 cut at the top 10% of meaning jumps and produced ~80-token chunks (about 20 s each) on real
# videos: too fine. v2 cuts only at the top 5%. Both stay available so the benchmark can compare.
SEMANTIC_PERCENTILES = {"semantic_v1": 90.0, "semantic_v2": 95.0}

CHUNKER_NAMES = (
    "time_window_v1",
    "pause_v1",
    "semantic_v1",
    "semantic_v2",
    "turns_v1",
    "turns_v2",
)
# turns_v2 = turns_v1 + T7: chunks under this many tokens join a neighbour (chunking Exp 4)
TURNS_V2_MIN_TOKENS = 40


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
    if name in ("turns_v1", "turns_v2"):
        return TurnsChunker(
            max_tokens=250,
            pause_seconds=1.0,
            hard_gap_seconds=8.0,
            count_tokens=count_tokens,
            name=name,
            min_tokens=TURNS_V2_MIN_TOKENS if name == "turns_v2" else 0,
        )
    if name in SEMANTIC_PERCENTILES:
        if embed is None:
            raise ValueError(f"{name} needs an embed function")
        return SemanticChunker(
            embed=embed,
            buffer=1,
            breakpoint_percentile=SEMANTIC_PERCENTILES[name],
            max_tokens=300,
            count_tokens=count_tokens,
            name=name,
        )
    raise ValueError(f"unknown chunker {name!r}; valid names: {', '.join(CHUNKER_NAMES)}")
