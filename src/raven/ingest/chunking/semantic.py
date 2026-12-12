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
        # TODO(yash): implement.
        raise NotImplementedError

    def distances(self, vectors: Sequence[Sequence[float]]) -> list[float]:
        """Step 3: cosine distance between each pair of neighbouring vectors."""
        # TODO(yash): implement. numpy makes this short; plain Python is fine too.
        raise NotImplementedError

    def groups(self, segments: Sequence[Segment]) -> list[tuple[int, int]]:
        # TODO(yash): steps 2, 4 and 5, using context_texts and distances.
        raise NotImplementedError

    def chunk(self, segments: Sequence[Segment]) -> list[Chunk]:
        return build_chunks(segments, self.groups(segments), self.count_tokens)
