"""PauseChunker. Rules in raven/ingest/chunking/pause.py.

Most tests use 2-word segments and word_count, so "max_tokens=10" means "5 segments fit".
"""

import pytest
from tests.unit.ingest.helpers import back_to_back, long_transcript

from raven.ingest.chunking import PauseChunker
from raven.ingest.types import Segment, load_segments


def two_words(n: int, punctuate_every: int | None = None) -> list[Segment]:
    texts = []
    for i in range(n):
        end = "." if punctuate_every and (i + 1) % punctuate_every == 0 else ""
        texts.append(f"w{i} x{end}")
    return back_to_back(texts)  # no gaps at all


def with_gaps(sizes: list[int], gaps: dict[int, float] | None = None) -> list[Segment]:
    """Segments of the given word counts, back to back except for gaps[i] after segment i."""
    gaps = gaps or {}
    out, t = [], 0.0
    for i, size in enumerate(sizes):
        out.append(Segment(" ".join(f"w{i}_{k}" for k in range(size)), t, 2.0))
        t += 2.0 + gaps.get(i, 0.0)
    return out


# --- boundaries -------------------------------------------------------------------------


@pytest.mark.parametrize("ending", [".", "?", "!", "।"])
def test_sentence_punctuation_is_a_soft_boundary(ending):
    segs = back_to_back([f"yeh bahut accha hai{ending}", "next"])
    assert PauseChunker().is_soft_boundary(segs, 0)


def test_a_pause_is_a_soft_boundary_and_continuous_speech_is_not():
    segs = with_gaps([2, 2, 2], gaps={0: 1.0})  # exactly pause_seconds after segment 0
    chunker = PauseChunker(pause_seconds=1.0)
    assert chunker.is_soft_boundary(segs, 0)
    assert not chunker.is_soft_boundary(segs, 1)
    assert chunker.is_soft_boundary(segs, 2)  # the last segment always is


def test_hard_break_needs_a_long_gap():
    segs = with_gaps([2, 2, 2], gaps={0: 8.0, 1: 7.9})
    chunker = PauseChunker(hard_gap_seconds=8.0)
    assert chunker.is_hard_break(segs, 0)
    assert not chunker.is_hard_break(segs, 1)
    assert not chunker.is_hard_break(segs, 2)  # nothing after the last segment


# --- packing ----------------------------------------------------------------------------


def test_never_merges_across_a_long_silence(fixtures_dir):
    # The fixture talks about NVIDIA, goes quiet for ~26 s, talks about gold, goes quiet, signs off.
    segs = load_segments(fixtures_dir / "transcripts" / "synthetic_hinglish_nvda.json")
    groups = PauseChunker(max_tokens=1000, hard_gap_seconds=8.0).groups(segs)
    assert groups == [(0, 20), (21, 24), (25, 26)]


def test_on_overflow_ends_at_the_last_sentence_boundary():
    # Sentence ends after segments 2, 5, 8, 11. Five segments fit, so each chunk backs off
    # to the boundary instead of cutting mid-sentence.
    segs = two_words(12, punctuate_every=3)
    groups = PauseChunker(max_tokens=10, overlap_segments=0).groups(segs)
    assert groups == [(0, 2), (3, 5), (6, 8), (9, 11)]


def test_on_overflow_ends_at_the_last_pause():
    segs = with_gaps([2] * 10, gaps={2: 1.5, 6: 1.5})
    groups = PauseChunker(max_tokens=10, pause_seconds=1.0, overlap_segments=0).groups(segs)
    assert groups == [(0, 2), (3, 6), (7, 9)]


def test_without_any_boundary_it_cuts_at_the_token_limit():
    groups = PauseChunker(max_tokens=10, overlap_segments=0).groups(two_words(12))
    assert groups == [(0, 4), (5, 9), (10, 11)]


def test_overlap_repeats_the_last_segments():
    groups = PauseChunker(max_tokens=10, overlap_segments=1).groups(two_words(12))
    assert groups == [(0, 4), (4, 8), (8, 11)]


def test_no_overlap_across_a_hard_break():
    segs = with_gaps([2] * 8, gaps={3: 20.0})
    groups = PauseChunker(max_tokens=100, overlap_segments=2).groups(segs)
    assert groups == [(0, 3), (4, 7)]


def test_overlap_is_dropped_when_it_leaves_no_room():
    # Sizes 2, 6, 6 with max 8: chunk (0, 1). Overlapping segment 1 (6 words) plus segment 2
    # (6 words) = 12 > 8, so the next chunk starts fresh at segment 2.
    segs = with_gaps([2, 6, 6])
    groups = PauseChunker(max_tokens=8, overlap_segments=1).groups(segs)
    assert groups == [(0, 1), (2, 2)]


def test_an_oversized_segment_becomes_its_own_chunk():
    segs = with_gaps([3, 20, 3])
    chunks = PauseChunker(max_tokens=10, overlap_segments=0).chunk(segs)
    assert [(c.first_segment, c.last_segment) for c in chunks] == [(0, 0), (1, 1), (2, 2)]
    assert chunks[1].token_count == 20


def test_token_limit_holds_on_a_long_transcript():
    chunker = PauseChunker(max_tokens=60, overlap_segments=1)
    for c in chunker.chunk(long_transcript()):
        assert c.token_count <= 60 or c.first_segment == c.last_segment


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_tokens": 0},
        {"overlap_segments": -1},
        {"pause_seconds": 0},
        {"pause_seconds": 10, "hard_gap_seconds": 5},
    ],
)
def test_invalid_settings_are_rejected(kwargs):
    with pytest.raises(ValueError):
        PauseChunker(**kwargs)


def test_no_back_off_when_everything_fits():
    # The whole transcript fits in one chunk, so there is no overflow and nothing to back off
    # from, even though there is a pause after segment 2.
    segs = with_gaps([2] * 6, gaps={2: 1.5})
    assert PauseChunker(max_tokens=100, overlap_segments=0).groups(segs) == [(0, 5)]


def test_no_back_off_at_a_hard_break():
    # The chunk stops at the hard break (after segment 3), not at the earlier pause.
    segs = with_gaps([2] * 8, gaps={1: 1.5, 3: 20.0})
    assert PauseChunker(max_tokens=100, overlap_segments=0).groups(segs) == [(0, 3), (4, 7)]


def test_back_off_ignores_boundaries_inside_the_overlap():
    # Sentence end after segment 4 only. Chunk 2 starts at 4 (overlap 1); when it overflows,
    # backing off to 4 would add nothing new, so it cuts at the token limit instead (rule 5).
    texts = [f"w{i} x." if i == 4 else f"w{i} x" for i in range(12)]
    groups = PauseChunker(max_tokens=10, overlap_segments=1).groups(back_to_back(texts))
    assert groups == [(0, 4), (4, 8), (8, 11)]
