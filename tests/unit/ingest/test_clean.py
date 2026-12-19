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
