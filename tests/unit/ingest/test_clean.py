"""clean_text / clean_segments. See the rules in raven/ingest/clean.py."""

import pytest

from raven.ingest.clean import clean_segments, clean_text
from raven.ingest.types import Segment, load_segments


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("[Music]", ""),
        ("[संगीत]", ""),  # Hindi auto-captions tag music like this
        ("hello [Applause] everyone", "hello everyone"),
        ("s&amp;p 500 is up", "s&p 500 is up"),
        ("don&#39;t buy now", "don't buy now"),
        ("so uh nvidia ka stock", "so nvidia ka stock"),
        ("Um, I think UHH yes", ", I think yes"),  # fillers go, punctuation stays
        ("umbrella insurance", "umbrella insurance"),  # whole words only
        ("line one\nline two", "line one line two"),
        ("   lots    of   space  ", "lots of space"),
        ("NVIDIA Blackwell", "NVIDIA Blackwell"),  # casing is preserved
    ],
)
def test_clean_text(raw, expected):
    assert clean_text(raw) == expected


def test_empty_segments_are_dropped_and_order_and_starts_are_kept():
    raw = [
        Segment("[Music]", 0.0, 3.0),
        Segment("hello", 3.0, 2.0),
        Segment("uh", 5.0, 1.0),
        Segment("nvidia", 6.0, 2.0),
    ]
    cleaned = clean_segments(raw)
    assert [s.text for s in cleaned] == ["hello", "nvidia"]
    assert [s.start for s in cleaned] == [3.0, 6.0]


def test_overlapping_auto_captions_are_trimmed_to_the_next_start():
    # Rolling captions: each line stays on screen after the next one appears.
    raw = [Segment("a", 0.0, 4.0), Segment("b", 2.5, 4.0), Segment("c", 5.0, 2.0)]
    cleaned = clean_segments(raw)
    assert [s.start for s in cleaned] == [0.0, 2.5, 5.0]  # starts untouched
    assert [s.end for s in cleaned] == [2.5, 5.0, 7.0]


def test_overlap_is_fixed_against_the_next_KEPT_segment():
    raw = [Segment("a", 0.0, 10.0), Segment("[Music]", 3.0, 2.0), Segment("b", 6.0, 2.0)]
    cleaned = clean_segments(raw)
    assert [(s.text, s.end) for s in cleaned] == [("a", 6.0), ("b", 8.0)]


def test_non_overlapping_durations_are_not_touched():
    raw = [Segment("a", 0.0, 2.0), Segment("b", 10.0, 2.0)]  # a gap is real, keep it
    assert clean_segments(raw) == raw


def test_cleaning_is_idempotent(fixtures_dir):
    raw = load_segments(fixtures_dir / "transcripts" / "synthetic_hinglish_nvda.json")
    once = clean_segments(raw)
    assert clean_segments(once) == once


def test_fixture_end_to_end(fixtures_dir):
    raw = load_segments(fixtures_dir / "transcripts" / "synthetic_hinglish_nvda.json")
    cleaned = clean_segments(raw)
    texts = [s.text for s in cleaned]
    assert "[Music]" not in " ".join(texts)
    assert "so nvidia ka stock pichle 6 months mein" in texts
    assert all(a.end <= b.start for a, b in zip(cleaned, cleaned[1:], strict=False))
    assert len(cleaned) == len(raw) - 2  # the two [Music] lines


# --- ">>" speaker-change markers (auto captions) -------------------------------------------


def test_a_line_is_split_at_each_speaker_change_marker():
    # YouTube's auto captions put ">>" where the speaker changes, often mid-line. Splitting there
    # lets each part get its own speaker instead of the whole line going to one person.
    raw = [Segment("three or four times >> Twice, not even", 10.0, 4.0)]
    parts = clean_segments(raw)
    assert [p.text for p in parts] == ["three or four times", "Twice, not even"]
    # times split in proportion to words (4 + 3 words over 4 s); the line's span is kept
    assert parts[0].start == 10.0
    assert parts[1].start == pytest.approx(10.0 + 4.0 * 4 / 7)
    assert parts[1].end == pytest.approx(14.0)
    assert parts[0].end == pytest.approx(parts[1].start)


def test_a_leading_marker_is_dropped_without_a_split():
    raw = [Segment(">> Very honest and nice.", 5.0, 2.0)]
    assert clean_segments(raw) == [Segment("Very honest and nice.", 5.0, 2.0)]


def test_several_markers_and_empty_parts():
    raw = [Segment("Right. >> >> Yes. >> No", 0.0, 3.0)]
    parts = clean_segments(raw)
    assert [p.text for p in parts] == ["Right.", "Yes.", "No"]
    assert [round(p.start, 3) for p in parts] == [0.0, 1.0, 2.0]


def test_splitting_is_idempotent():
    raw = [Segment("a b >> c d", 0.0, 4.0), Segment(">> e", 4.0, 1.0)]
    once = clean_segments(raw)
    assert clean_segments(once) == once
