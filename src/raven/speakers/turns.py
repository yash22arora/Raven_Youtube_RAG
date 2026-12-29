"""Speaker turns from diarization, and which speaker a caption segment or a chunk belongs to.

Diarization (pyannote) answers "who speaks when" with anonymous labels:

    Turn(0.0, 12.4, "SPEAKER_00"), Turn(12.1, 30.0, "SPEAKER_01"), ...

Turns can overlap (people talk over each other) and leave gaps (silence, music). The YouTube
captions stay the text; these functions only decide which label goes with which caption
segment or chunk. Names come later (raven.speakers naming), so everything here is about labels.

Rules (the tests check each one):

  label_segments(segments, turns)       one label per caption segment, for the turn chunker
    G1. A segment's label is the label with the most overlap with it, adding up all of that
        label's turns.
    G2. Ties go to the label whose first overlapping turn starts first.
    G3. A segment whose best overlap is under MIN_SEGMENT_SHARE of its own duration gets None
        (music, silence, or a diarization miss). A zero-length segment uses its start instant:
        the label of a turn containing it, else None.

  merge_turns(turns, max_gap)           smooth pyannote's output before storing it
    M1. Two turns of the same label merge when the gap between them is at most max_gap seconds
        and no other label speaks inside that gap. pyannote cuts a turn at every breath; people
        (and the benchmark) treat those as one turn.
    M2. Turns of other labels are untouched; the result is sorted by start.

  speakers_for_span(turns, start, end)  the labels of a chunk, for retrieval filters
    P1. Every label that speaks at least min_overlap_seconds inside the span, or the whole
        span when the span is shorter than that.
    P2. Most speaking time first; ties go to the label whose first overlapping turn starts first.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from raven.ingest.types import Segment

MIN_SEGMENT_SHARE = 0.3
MIN_SPEAKER_OVERLAP_SECONDS = 3.0
MERGE_GAP_SECONDS = 1.0  # see docs/experiments/diarization.md, Exp 1


@dataclass(frozen=True, slots=True)
class Turn:
    start: float
    end: float
    label: str

    def to_dict(self) -> dict:
        return {"start": self.start, "end": self.end, "label": self.label}

    @classmethod
    def from_dict(cls, d: dict) -> "Turn":
        return cls(float(d["start"]), float(d["end"]), str(d["label"]))


def _overlap(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    return max(0.0, min(a_end, b_end) - max(a_start, b_start))


def _ranked_labels(turns: Sequence[Turn], start: float, end: float) -> list[tuple[str, float]]:
    """(label, seconds) of every label overlapping [start, end], most first (G1/G2, P2)."""
    seconds: dict[str, float] = {}
    first: dict[str, float] = {}
    for t in turns:
        o = _overlap(start, end, t.start, t.end)
        if o <= 0:
            continue
        seconds[t.label] = seconds.get(t.label, 0.0) + o
        first[t.label] = min(first.get(t.label, t.start), t.start)
    return sorted(seconds.items(), key=lambda kv: (-kv[1], first[kv[0]]))


def label_segments(segments: Sequence[Segment], turns: Sequence[Turn]) -> list[str | None]:
    """One speaker label (or None) per caption segment (G1-G3)."""
    labels: list[str | None] = []
    for seg in segments:
        if seg.duration <= 0:
            inside = [t for t in turns if t.start <= seg.start < t.end]
            labels.append(min(inside, key=lambda t: t.start).label if inside else None)
            continue
        ranked = _ranked_labels(turns, seg.start, seg.end)
        if ranked and ranked[0][1] >= MIN_SEGMENT_SHARE * seg.duration:
            labels.append(ranked[0][0])
        else:
            labels.append(None)
    return labels


def speakers_for_span(
    turns: Sequence[Turn],
    start: float,
    end: float,
    min_overlap_seconds: float = MIN_SPEAKER_OVERLAP_SECONDS,
) -> list[str]:
    """Labels speaking inside [start, end], most speaking time first (P1-P2)."""
    needed = min(min_overlap_seconds, end - start)
    return [label for label, s in _ranked_labels(turns, start, end) if s > 0 and s >= needed]


# A label whose raw turns average under this is not a person (crosstalk, music, a stray mic).
# Across 38 voices in 6 episodes: the 3 non-people average 0.25-0.37 s, every real person
# 0.88 s or more (Badshah, an interjector, is lowest). See docs/experiments/questions.md, Exp 9.
NON_SPEECH_MEAN_SECONDS = 0.5


def non_speech_labels(raw_turns: Sequence[Turn], keep: Iterable[str] = ()) -> set[str]:
    """X1: labels whose raw turns average under NON_SPEECH_MEAN_SECONDS, except those in `keep`
    (verified people). Their words stay in the transcript but are credited to nobody: no name,
    never an asker or answerer, not a chunk speaker, skipped by naming."""
    total: dict[str, float] = {}
    count: dict[str, int] = {}
    for t in raw_turns:
        total[t.label] = total.get(t.label, 0.0) + (t.end - t.start)
        count[t.label] = count.get(t.label, 0) + 1
    kept = set(keep)
    return {
        lab
        for lab, n in count.items()
        if lab not in kept and total[lab] / n < NON_SPEECH_MEAN_SECONDS
    }


def merge_turns(turns: Sequence[Turn], max_gap: float = MERGE_GAP_SECONDS) -> list[Turn]:
    """Join same-label turns separated by a short pause with no one else speaking (M1-M2)."""
    ordered = sorted(turns, key=lambda t: (t.start, t.end))
    merged: list[Turn] = []
    last_by_label: dict[str, int] = {}
    for t in ordered:
        i = last_by_label.get(t.label)
        if i is not None:
            prev = merged[i]
            gap_start, gap_end = prev.end, t.start
            interrupted = gap_end > gap_start and any(
                o.label != t.label and _overlap(gap_start, gap_end, o.start, o.end) > 0
                for o in ordered
            )
            if gap_end - gap_start <= max_gap and not interrupted:
                merged[i] = Turn(prev.start, max(prev.end, t.end), t.label)
                continue
        merged.append(t)
        last_by_label[t.label] = len(merged) - 1
    return sorted(merged, key=lambda t: (t.start, t.end))
