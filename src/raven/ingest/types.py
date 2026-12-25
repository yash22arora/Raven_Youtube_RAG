"""The two shapes everything in ingestion passes around.

Segment  one caption line as YouTube gives it: a few words with a start time and duration.
Chunk    a group of consecutive segments that gets embedded and retrieved as one unit.

Every chunk remembers which segments it came from (first_segment..last_segment, inclusive).
That is what keeps timestamps exact: a chunk's start is its first segment's start and its end
is its last segment's end. Nothing is interpolated or guessed, with one exception: a caption
line split at a ">>" speaker change, whose parts are timed by word share (raven.ingest.clean
rule 5).
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

TokenCounter = Callable[[str], int]


@dataclass(frozen=True, slots=True)
class Segment:
    text: str
    start: float
    duration: float

    @property
    def end(self) -> float:
        return self.start + self.duration


@dataclass(frozen=True, slots=True)
class Chunk:
    index: int
    text: str
    start_seconds: float
    end_seconds: float
    first_segment: int  # index into the CLEANED segment list, inclusive
    last_segment: int  # inclusive
    token_count: int
    # Text embedded together with `text` but never shown or quoted, e.g. "Q (Nikhil Kamath): ..."
    # on the later parts of a long answer (turns_v1). None for every other chunker.
    context: str | None = None


def word_count(text: str) -> int:
    """Cheap, deterministic token estimate. Tests use this so they never need tiktoken."""
    return len(text.split())


_encoder = None


def tiktoken_count(text: str) -> int:
    """Real token count for OpenAI embedding models (cl100k_base).

    Lazy: the encoding file is downloaded and cached on first use, so tests never touch it.
    """
    global _encoder
    if _encoder is None:
        import tiktoken

        _encoder = tiktoken.get_encoding("cl100k_base")
    return len(_encoder.encode(text))


def build_chunks(
    segments: Sequence[Segment],
    groups: Sequence[tuple[int, int]],
    count_tokens: TokenCounter = word_count,
) -> list[Chunk]:
    """Turn (first, last) index pairs into Chunk objects.

    Chunkers only decide WHICH segments go together. This function does the rest
    identically for all of them: join the text, take the timestamps from the boundary
    segments, number the chunks, count tokens.
    """
    chunks: list[Chunk] = []
    for index, (first, last) in enumerate(groups):
        if not 0 <= first <= last < len(segments):
            raise ValueError(f"bad group ({first}, {last}) for {len(segments)} segments")
        text = " ".join(s.text for s in segments[first : last + 1])
        chunks.append(
            Chunk(
                index=index,
                text=text,
                start_seconds=segments[first].start,
                end_seconds=segments[last].end,
                first_segment=first,
                last_segment=last,
                token_count=count_tokens(text),
            )
        )
    return chunks


class HasContext(Protocol):
    text: str
    context: str | None


def embedding_text(chunk: HasContext) -> str:
    """What gets embedded for a chunk: its context (if any) above its text.

    `text` alone stays the quote that is shown to people.
    """
    return f"{chunk.context}\n\n{chunk.text}" if chunk.context else chunk.text


def load_segments(path: str | Path) -> list[Segment]:
    """Read a transcript JSON file ({"segments": [{text, start, duration}, ...]})."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [Segment(s["text"], float(s["start"]), float(s["duration"])) for s in data["segments"]]
