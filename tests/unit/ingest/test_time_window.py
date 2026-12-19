"""TimeWindowChunker. Rules in raven/ingest/chunking/time_window.py."""

import pytest
from tests.unit.ingest.helpers import every

from raven.ingest.chunking import TimeWindowChunker
from raven.ingest.types import Segment


def test_windows_start_every_step_seconds_and_overlap():
    # Segments start at 0, 5, 10, ... 145. Window 60, overlap 15 -> step 45.
    # Anchors at 0, 45, 90: [0,60) [45,105) [90,150); the last one reaches the final segment.
    segs = every(5, 30)
    groups = TimeWindowChunker(window_seconds=60, overlap_seconds=15).groups(segs)
    assert groups == [(0, 11), (9, 20), (18, 29)]


def test_no_overlap_means_back_to_back_windows():
    segs = every(10, 12)  # starts 0..110
    groups = TimeWindowChunker(window_seconds=30, overlap_seconds=0).groups(segs)
    assert groups == [(0, 2), (3, 5), (6, 8), (9, 11)]


def test_window_end_index_uses_start_times_only():
    # The segment starting at 59 runs to 65, past the window edge, but still belongs to [0,60).
    segs = [Segment("a", 0, 2), Segment("b", 59, 6), Segment("c", 60, 2)]
    chunker = TimeWindowChunker(window_seconds=60, overlap_seconds=0)
    assert chunker.window_end_index(segs, 0) == 1  # 60 is outside [0, 60)
    assert chunker.window_end_index(segs, 2) == 2
    assert chunker.groups(segs) == [(0, 1), (2, 2)]


def test_windows_are_anchored_to_speech_not_to_video_time_zero():
    # The first words come at 50 s (a long intro was removed).
    segs = [Segment(f"w{i}", 50 + i * 5, 2) for i in range(11)]  # starts 50..100
    groups = TimeWindowChunker(window_seconds=60, overlap_seconds=15).groups(segs)
    assert groups == [(0, 10)]  # one window [50, 110) holds everything


def test_after_a_long_silence_the_next_window_starts_at_the_next_words():
    talk1 = [Segment(f"a{i}", i * 5, 2) for i in range(5)]  # 0..20
    talk2 = [Segment(f"b{i}", 100 + i * 5, 2) for i in range(9)]  # 100..140
    groups = TimeWindowChunker(window_seconds=60, overlap_seconds=15).groups(talk1 + talk2)
    assert groups == [(0, 4), (5, 13)]


def test_a_window_that_would_add_nothing_new_is_replaced():
    # Anchor 0 -> [0,60) holds 0, 50, 55. The step anchor (50) would give [50,110) = the same
    # last segment, so the next window starts right after: at the segment at 200 s.
    segs = [Segment("a", 0, 2), Segment("b", 50, 2), Segment("c", 55, 2), Segment("d", 200, 2)]
    groups = TimeWindowChunker(window_seconds=60, overlap_seconds=15).groups(segs)
    assert groups == [(0, 2), (3, 3)]


@pytest.mark.parametrize(("window", "overlap"), [(0, 0), (60, 60), (60, -1), (30, 45)])
def test_invalid_settings_are_rejected(window, overlap):
    with pytest.raises(ValueError):
        TimeWindowChunker(window_seconds=window, overlap_seconds=overlap)
