"""Speaker labels for caption segments and chunks. Rules in raven/speakers/turns.py."""

from raven.ingest.types import Segment
from raven.speakers.turns import Turn, label_segments, speakers_for_span

A, B = "SPEAKER_00", "SPEAKER_01"
TURNS = [Turn(0, 10, A), Turn(10, 20, B), Turn(20, 30, A)]


def seg(start, duration):
    return Segment("w", start, duration)


# ---------------------------------------------------------------- label_segments (G1-G3)


def test_segment_inside_one_turn():
    assert label_segments([seg(2, 3), seg(12, 3)], TURNS) == [A, B]


def test_segment_across_a_boundary_goes_to_the_bigger_share():
    assert label_segments([seg(7, 4)], TURNS) == [A]  # 3 s of A vs 1 s of B
    assert label_segments([seg(9, 4)], TURNS) == [B]  # 1 s of A vs 3 s of B


def test_split_turns_of_one_label_add_up():
    # A speaks 0-2 and 4-6 (4 s), B speaks 2-4.5 (2.5 s): A wins although B's turn is longest
    turns = [Turn(0, 2, A), Turn(2, 4.5, B), Turn(4, 6, A)]
    assert label_segments([seg(0, 6)], turns) == [A]


def test_tie_goes_to_whoever_spoke_first():
    assert label_segments([seg(8, 4)], TURNS) == [A]  # 2 s each, A's turn starts first


def test_overlapping_speech_counts_for_both():
    turns = [Turn(0, 10, A), Turn(5, 10, B)]
    assert label_segments([seg(6, 3)], turns) == [A]  # 3 s each; A's turn started first
    assert speakers_for_span(turns, 6, 9) == [A, B]


def test_mostly_silence_is_none():
    turns = [Turn(0, 10, A), Turn(30, 40, B)]
    assert label_segments([seg(9, 10)], turns) == [None]  # 1 s of speech in 10 s < 30%
    assert label_segments([seg(7, 10)], turns) == [A]  # 3 s = 30%


def test_zero_length_segment_uses_its_start():
    assert label_segments([seg(15, 0), seg(35, 0)], TURNS) == [B, None]


def test_no_turns_no_labels():
    assert label_segments([seg(0, 5)], []) == [None]


# ---------------------------------------------------------------- speakers_for_span (P1-P2)


def test_chunk_speakers_most_speaking_first():
    assert speakers_for_span(TURNS, 5, 30) == [A, B]  # A 5+10 s, B 10 s
    assert speakers_for_span(TURNS, 9, 22) == [B, A]  # B 10 s, A 3 s


def test_a_sliver_does_not_make_someone_a_speaker():
    assert speakers_for_span(TURNS, 8, 18) == [B]  # A speaks only 2 s here, under 3 s


def test_short_chunk_needs_only_its_own_length():
    assert speakers_for_span(TURNS, 12, 14) == [B]


def test_no_turns_no_speakers():
    assert speakers_for_span([], 0, 60) == []


def test_turn_round_trips_through_json():
    assert Turn.from_dict(Turn(1.5, 3.0, A).to_dict()) == Turn(1.5, 3.0, A)


# ---------------------------------------------------------------- merge_turns (M1-M2)


def test_short_pause_merges():
    from raven.speakers.turns import merge_turns

    got = merge_turns([Turn(0, 5, A), Turn(5.6, 9, A), Turn(20, 30, B)], max_gap=1.0)
    assert got == [Turn(0, 9, A), Turn(20, 30, B)]


def test_long_pause_does_not_merge():
    from raven.speakers.turns import merge_turns

    assert merge_turns([Turn(0, 5, A), Turn(6.5, 9, A)], max_gap=1.0) == [
        Turn(0, 5, A),
        Turn(6.5, 9, A),
    ]


def test_someone_else_in_the_gap_stops_the_merge():
    from raven.speakers.turns import merge_turns

    turns = [Turn(0, 5, A), Turn(5.1, 5.6, B), Turn(5.8, 9, A)]
    assert merge_turns(turns, max_gap=1.0) == turns


def test_chains_and_overlapping_same_label_turns_merge():
    from raven.speakers.turns import merge_turns

    turns = [Turn(0, 2, A), Turn(1.5, 3, A), Turn(3.5, 4, A), Turn(4.5, 6, A)]
    assert merge_turns(turns, max_gap=1.0) == [Turn(0, 6, A)]


# X1: non-speech labels


def test_labels_averaging_under_half_a_second_are_non_speech():
    from raven.speakers.turns import non_speech_labels

    turns = [Turn(0, 10, "A"), Turn(10, 12, "B"), Turn(12, 12.9, "B")]  # B averages 1.45 s
    turns += [Turn(5 + i, 5.3 + i, "X") for i in range(4)]  # X: 0.3 s slivers inside A
    turns += [Turn(20, 23.3, "X")]
    assert non_speech_labels(turns[:7]) == {"X"}
    # a longer stray turn lifts the mean (4 x 0.3 + 3.3) / 5 = 0.9 s: then X counts as speech
    assert non_speech_labels(turns) == set()
    assert non_speech_labels(turns[:7], keep=["X"]) == set()  # a verified person is never dropped
