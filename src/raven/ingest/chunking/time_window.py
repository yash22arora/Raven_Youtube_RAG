"""Strategy 1: fixed time windows with overlap. The baseline.

Idea: cover the video with windows of `window_seconds`, each starting about `step` seconds
after the previous one, where step = window_seconds - overlap_seconds. With 60 s windows and
15 s overlap, the windows start roughly every 45 s and each shares about 15 s with the next.

Why overlap: an argument that starts at 0:58 and finishes at 1:10 would be cut in half by
non-overlapping windows. Overlap means at least one chunk holds it whole.

Why it's the baseline: it's simple and predictable, and it ignores meaning completely. The
other two strategies have to beat it on the benchmark to earn their extra complexity.

Windows are anchored to SPEECH, not to video time 0. Each window starts exactly at a
segment's start. That way a long silence or a removed intro never produces empty windows or
half-empty duplicate chunks.

Exact rules (the tests check each one):
  1. The first window is anchored at segment 0.
  2. A window anchored at segment a contains every segment whose START is in
     [a.start, a.start + window_seconds). A segment is never split, and membership is
     decided by its start only. Since segments are sorted, that is a contiguous range (a, last).
  3. Stop once a window contains the final segment.
  4. Next anchor: the first segment whose start >= a.start + step.
     But if the window from that anchor would add nothing new (its last segment is not after
     the current window's last segment, which happens after a long silence), anchor the next
     window at the segment right after the current window's last one instead.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

from raven.ingest.types import Chunk, Segment, TokenCounter, build_chunks, word_count


@dataclass
class TimeWindowChunker:
    window_seconds: float = 60.0
    overlap_seconds: float = 15.0
    count_tokens: TokenCounter = field(default=word_count, repr=False)
    name: str = "time_window_v1"

    def __post_init__(self) -> None:
        if self.window_seconds <= 0:
            raise ValueError("window_seconds must be > 0")
        if not 0 <= self.overlap_seconds < self.window_seconds:
            raise ValueError("need 0 <= overlap_seconds < window_seconds")

    @property
    def step(self) -> float:
        return self.window_seconds - self.overlap_seconds

    def window_end_index(self, segments: Sequence[Segment], anchor: int) -> int:
        """Rule 2: index of the last segment in the window anchored at `anchor`."""
        window_limit = segments[anchor].start + self.window_seconds
        last = anchor
        # Walk right while the NEXT segment still starts inside [anchor.start, window_limit).
        # Only start times matter: a segment that starts at 59 s and runs to 65 s is in.
        while last + 1 < len(segments) and segments[last + 1].start < window_limit:
            last += 1
        return last

    def groups(self, segments: Sequence[Segment]) -> list[tuple[int, int]]:
        groups: list[tuple[int, int]] = []
        anchor = 0  # rule 1: the first window starts at the first segment
        while anchor < len(segments):
            last = self.window_end_index(segments, anchor)
            groups.append((anchor, last))
            if last == len(segments) - 1:
                break  # rule 3: this window reached the final segment

            # Rule 4: the next window starts ~step seconds later, at the first segment that
            # starts at or after anchor.start + step ...
            next_anchor = self._first_index_at_or_after(
                segments, segments[anchor].start + self.step, begin=anchor + 1
            )
            # ... unless that window would add nothing new (happens after a long silence):
            # then start right after this window's last segment instead.
            if next_anchor > last or self.window_end_index(segments, next_anchor) <= last:
                next_anchor = last + 1
            anchor = next_anchor
        return groups

    @staticmethod
    def _first_index_at_or_after(segments: Sequence[Segment], time: float, begin: int) -> int:
        """First index >= `begin` whose segment starts at or after `time` (len if none)."""
        index = begin
        while index < len(segments) and segments[index].start < time:
            index += 1
        return index

    def chunk(self, segments: Sequence[Segment]) -> list[Chunk]:
        return build_chunks(segments, self.groups(segments), self.count_tokens)
