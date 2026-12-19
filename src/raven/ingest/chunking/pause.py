"""Strategy 2: pause- and punctuation-aware packing (the "sentence" chunker for speech).

Problem: classic sentence chunkers split on . ? ! but auto-captions have NO punctuation.
Speech has its own sentence markers though: people pause between thoughts. So a "soft
boundary" is either a pause or, when the captions do have punctuation (creator-uploaded
captions often do), a sentence-ending mark.

Definitions (gap = next segment's start minus this segment's end):
  soft boundary after segment i  if  gap(i) >= pause_seconds
                                  or segment i's text ends with one of  . ? ! ।
                                     (। is the Hindi full stop, the danda)
  hard break after segment i     if  gap(i) >= hard_gap_seconds
                                     (a long silence usually means a new topic or an edit)

Packing rules (the tests check each one):
  1. Start a chunk at segment `s`. Keep adding the next segment while the chunk's token count
     stays <= max_tokens AND you would not cross a hard break.
  2. When you have to stop (next segment would overflow, a hard break, or end of input):
       - at end of input or at a hard break: end the chunk right there;
       - otherwise (token overflow): end it at the LAST soft boundary inside the chunk if there
         is one, so chunks end where a thought ends; if there is none, end it where you are.
  3. A single segment larger than max_tokens becomes a chunk on its own.
  4. Overlap: the next chunk starts `overlap_segments` segments before the previous chunk's
     end, i.e. next.first = prev.last - overlap_segments + 1, but
       - always at least prev.first + 1 (so you always make progress),
       - never before a hard break: after a hard break the next chunk starts fresh at the
         segment right after it (no overlap across a hard break), and
       - if the overlap would leave no room for even one new segment (the overlap segments
         plus segment prev.last + 1 together exceed max_tokens), drop the overlap and start
         at prev.last + 1.
  5. Every chunk must add something new: when backing off to a soft boundary (rule 2), only
     boundaries AFTER the previous chunk's last segment count.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

from raven.ingest.types import Chunk, Segment, TokenCounter, build_chunks, word_count

SENTENCE_END = (".", "?", "!", "।")


@dataclass
class PauseChunker:
    max_tokens: int = 250
    pause_seconds: float = 1.0
    hard_gap_seconds: float = 8.0
    overlap_segments: int = 1
    count_tokens: TokenCounter = field(default=word_count, repr=False)
    name: str = "pause_v1"

    def __post_init__(self) -> None:
        if self.max_tokens <= 0:
            raise ValueError("max_tokens must be > 0")
        if self.overlap_segments < 0:
            raise ValueError("overlap_segments must be >= 0")
        if not 0 < self.pause_seconds <= self.hard_gap_seconds:
            raise ValueError("need 0 < pause_seconds <= hard_gap_seconds")

    def is_soft_boundary(self, segments: Sequence[Segment], i: int) -> bool:
        """True if a chunk may end nicely after segment i."""
        if i >= len(segments) - 1:
            return True  # last segment is always a soft boundary
        gap = segments[i + 1].start - segments[i].end
        return gap >= self.pause_seconds or segments[i].text.endswith(SENTENCE_END)

    def is_hard_break(self, segments: Sequence[Segment], i: int) -> bool:
        """True if no chunk may contain both segment i and segment i+1."""
        if i >= len(segments) - 1:
            return False
        gap = segments[i + 1].start - segments[i].end
        return gap >= self.hard_gap_seconds

    def _tokens(self, segments: Sequence[Segment], first: int, last: int) -> int:
        """Token count of segments first..last joined, the same way build_chunks joins them."""
        return self.count_tokens(" ".join(s.text for s in segments[first : last + 1]))

    def _grow(self, segments: Sequence[Segment], start: int) -> int:
        """Rule 1: extend a chunk from `start` while the next segment fits and no hard break."""
        end = start
        while (
            end + 1 < len(segments)
            and not self.is_hard_break(segments, end)
            and self._tokens(segments, start, end + 1) <= self.max_tokens
        ):
            end += 1
        return end

    def groups(self, segments: Sequence[Segment]) -> list[tuple[int, int]]:
        groups: list[tuple[int, int]] = []
        last_index = len(segments) - 1
        start, prev_last = 0, -1
        while start <= last_index:
            end = self._grow(segments, start)

            # Rule 2: decide where to cut. Back off only when growth stopped because the next
            # segment would overflow; at the end of input or a hard break, cut right here.
            cut = end
            stopped_by_overflow = end < last_index and not self.is_hard_break(segments, end)
            if stopped_by_overflow:
                # Rule 5: only boundaries after the previous chunk's end, so we add something new.
                lowest = max(start, prev_last + 1)
                for i in range(end, lowest - 1, -1):
                    if self.is_soft_boundary(segments, i):
                        cut = i
                        break
            groups.append((start, cut))
            if cut == last_index:
                break

            # Rule 4: where the next chunk starts.
            if self.is_hard_break(segments, cut):
                next_start = cut + 1  # fresh start, no overlap across a long silence
            else:
                next_start = max(start + 1, cut - self.overlap_segments + 1)
                if self._tokens(segments, next_start, cut + 1) > self.max_tokens:
                    next_start = cut + 1  # overlap would leave no room for a new segment
            start, prev_last = next_start, cut
        return groups

    def chunk(self, segments: Sequence[Segment]) -> list[Chunk]:
        return build_chunks(segments, self.groups(segments), self.count_tokens)
