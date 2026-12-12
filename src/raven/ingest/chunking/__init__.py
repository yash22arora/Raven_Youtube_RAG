"""Chunking strategies.

Every chunker has the same shape:
    name             stored in transcript_chunks.chunker, e.g. "time_window_v1"
    groups(segs)     -> [(first, last), ...]  which segments go together   <- the strategy
    chunk(segs)      -> [Chunk, ...]          shared: build_chunks() does the rest

Bump the version in `name` whenever the algorithm or its defaults change, so chunks made by
the old and new versions never get mixed up in the database.
"""

from collections.abc import Sequence
from typing import Protocol

from raven.ingest.chunking.pause import PauseChunker
from raven.ingest.chunking.semantic import SemanticChunker
from raven.ingest.chunking.time_window import TimeWindowChunker
from raven.ingest.types import Chunk, Segment


class Chunker(Protocol):
    name: str

    def groups(self, segments: Sequence[Segment]) -> list[tuple[int, int]]: ...

    def chunk(self, segments: Sequence[Segment]) -> list[Chunk]: ...


__all__ = ["Chunker", "PauseChunker", "SemanticChunker", "TimeWindowChunker"]
