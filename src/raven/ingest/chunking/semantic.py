"""Strategy 3: semantic breakpoints. Split where the MEANING changes.

The pause chunker can't see a topic change if the creator goes straight from NVIDIA to gold
without pausing. This one embeds the transcript piece by piece and cuts where two
neighbouring pieces stop being about the same thing.

Algorithm (the tests check each step):
  1. Context window: for each segment i, build the text of segments i-buffer .. i+buffer
     (clipped at the ends), joined with single spaces. A single caption line is too short
     to embed meaningfully; a little context around it is not.
  2. Embed ALL those texts in ONE call to `embed` (one API request per video, not hundreds).
  3. distance(i) = 1 - cosine_similarity(vector i, vector i+1), for i = 0 .. n-2.
  4. threshold = the `breakpoint_percentile` percentile of all distances (numpy.percentile,
     default linear interpolation). Break after segment i where distance(i) > threshold
     (strictly greater: if every distance is equal, nothing breaks).
  5. The groups between breaks are the chunks. Any group whose token count is over
     max_tokens is split greedily into consecutive pieces of at most max_tokens each
     (a single oversized segment stays on its own). No overlap in this strategy.
  Edge cases: no segments -> []. One segment -> one chunk, and `embed` is NOT called.

Why a percentile and not a fixed threshold: "how different is different" depends on the
video and the embedding model. A percentile adapts: with 90 you get roughly the top 10% of
jumps as breaks, whatever the absolute numbers are.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import numpy as np

from raven.ingest.types import Chunk, Segment, TokenCounter, build_chunks, word_count

Embedder = Callable[[list[str]], list[list[float]]]


@dataclass
class SemanticChunker:
    embed: Embedder = field(repr=False)
    buffer: int = 1
    breakpoint_percentile: float = 90.0
    max_tokens: int = 300
    count_tokens: TokenCounter = field(default=word_count, repr=False)
    name: str = "semantic_v1"

    def __post_init__(self) -> None:
        if self.buffer < 0:
            raise ValueError("buffer must be >= 0")
        if not 0 < self.breakpoint_percentile < 100:
            raise ValueError("breakpoint_percentile must be between 0 and 100")
        if self.max_tokens <= 0:
            raise ValueError("max_tokens must be > 0")

    def context_texts(self, segments: Sequence[Segment]) -> list[str]:
        """Step 1: one text per segment, including `buffer` neighbours on each side."""
        texts = []
        for i in range(len(segments)):
            lo = max(0, i - self.buffer)  # clip at the start of the video
            hi = min(len(segments), i + self.buffer + 1)  # clip at the end (slice end is exclusive)
            texts.append(" ".join(s.text for s in segments[lo:hi]))
        return texts

    def distances(self, vectors: Sequence[Sequence[float]]) -> list[float]:
        """Step 3: cosine distance between each pair of neighbouring vectors."""
        if len(vectors) < 2:
            return []
        matrix = np.asarray(vectors, dtype=float)  # shape (n, dim)
        # Normalise every vector to length 1, so a dot product IS the cosine similarity.
        unit = matrix / np.linalg.norm(matrix, axis=1, keepdims=True)
        # Row i times row i+1, summed across dimensions: similarity of each neighbouring pair.
        similarity = np.sum(unit[:-1] * unit[1:], axis=1)
        return (1.0 - similarity).tolist()

    def groups(self, segments: Sequence[Segment]) -> list[tuple[int, int]]:
        if not segments:
            return []
        if len(segments) == 1:
            return [(0, 0)]  # nothing to compare, so no need to pay for an embedding call

        # Step 2: embed every context window in ONE call (one API request per video).
        vectors = self.embed(self.context_texts(segments))
        gaps = self.distances(vectors)  # gaps[i] = distance between moment i and moment i+1

        # Step 4: a "break" goes after segment i when its distance is unusually large for
        # THIS video: above the chosen percentile of all its distances.
        threshold = float(np.percentile(gaps, self.breakpoint_percentile))
        topic_groups: list[tuple[int, int]] = []
        first = 0
        for i, distance in enumerate(gaps):
            if distance > threshold:  # strictly greater: equal distances never break
                topic_groups.append((first, i))
                first = i + 1
        topic_groups.append((first, len(segments) - 1))

        # Step 5: a topic can run for minutes; split any group that is over the token budget.
        groups: list[tuple[int, int]] = []
        for first, last in topic_groups:
            groups.extend(self._split_to_fit(segments, first, last))
        return groups

    def _split_to_fit(
        self, segments: Sequence[Segment], first: int, last: int
    ) -> list[tuple[int, int]]:
        """Greedily cut first..last into consecutive pieces of at most max_tokens each.

        A single segment that is larger than max_tokens on its own stays as its own piece.
        """
        pieces: list[tuple[int, int]] = []
        start = first
        while start <= last:
            end = start
            while end < last and self._tokens(segments, start, end + 1) <= self.max_tokens:
                end += 1
            pieces.append((start, end))
            start = end + 1
        return pieces

    def _tokens(self, segments: Sequence[Segment], first: int, last: int) -> int:
        return self.count_tokens(" ".join(s.text for s in segments[first : last + 1]))

    def chunk(self, segments: Sequence[Segment]) -> list[Chunk]:
        return build_chunks(segments, self.groups(segments), self.count_tokens)
