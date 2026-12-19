"""Chapters from descriptions and chunk topics. Rules are in raven/ingest/chapters.py."""

from itertools import pairwise

import pytest

from raven.ingest.chapters import Chapter, parse_chapters, parse_timestamp, topics_for_span

# ---------------------------------------------------------------- parse_timestamp (T1)


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("0:00", 0.0),
        ("00:00", 0.0),
        ("1:45", 105.0),
        ("12:30", 750.0),
        ("75:30", 4530.0),  # no hours: minutes can run past 59
        ("1:02:03", 3723.0),
        ("01:02:03", 3723.0),
    ],
)
def test_timestamp_formats(text, seconds):
    assert parse_timestamp(text) == seconds


@pytest.mark.parametrize("text", ["1:5", "1:60", "1:60:00", "1:2:03", "12", "a1:30", "1:30pm", ""])
def test_not_timestamps(text):
    assert parse_timestamp(text) is None


# ---------------------------------------------------------------- parse_chapters

AKSHAT_STYLE = """\
Join my community: https://example.com/community

Timestamps
0:00 Intro
1:45 - NVIDIA earnings
12:30 | Is it a buy?
(20:00) Q&A

Disclaimer: not investment advice.
"""


def titles(chapters):
    return [c.title for c in chapters]


def test_typical_description():
    chapters = parse_chapters(AKSHAT_STYLE, 1500)
    assert chapters == [
        Chapter(0, 105, "Intro"),
        Chapter(105, 750, "NVIDIA earnings"),
        Chapter(750, 1200, "Is it a buy?"),
        Chapter(1200, 1500, "Q&A"),
    ]


def test_timestamp_at_end_of_line_bullets_and_brackets():
    desc = "• Intro - 00:00\n▶ Gold vs Nifty [02:10]\n— Hinglish mein samjhte hain: 05:00"
    assert parse_chapters(desc, 600) == [
        Chapter(0, 130, "Intro"),
        Chapter(130, 300, "Gold vs Nifty"),
        Chapter(300, 600, "Hinglish mein samjhte hain"),
    ]


def test_hours_in_long_videos():
    desc = "0:00 Start\n30:00 Middle\n1:05:00 End"
    assert [c.start for c in parse_chapters(desc, 4000)] == [0, 1800, 3900]


def test_timestamp_in_the_middle_of_a_line_is_not_a_chapter():
    desc = "0:00 Intro\nWatch from 2:30 for the NVIDIA part\n3:00 NVIDIA\n6:00 Gold"
    assert titles(parse_chapters(desc, 600)) == ["Intro", "NVIDIA", "Gold"]


def test_line_with_two_timestamps_is_not_a_chapter():
    desc = "0:00 Intro\n1:00 - 2:00 skip this\n3:00 NVIDIA\n6:00 Gold"
    assert titles(parse_chapters(desc, 600)) == ["Intro", "NVIDIA", "Gold"]


def test_line_without_a_title_is_not_a_chapter():
    desc = "0:00 Intro\n1:00 -\n3:00 NVIDIA\n6:00 Gold"
    assert titles(parse_chapters(desc, 600)) == ["Intro", "NVIDIA", "Gold"]


def test_list_starts_at_zero():
    # C1: a timestamp mentioned before the list ("at 4:20 I explain") is ignored
    desc = "4:20 my favourite bit\n\n0:00 Intro\n1:00 NVIDIA\n2:00 Gold"
    assert titles(parse_chapters(desc, 300)) == ["Intro", "NVIDIA", "Gold"]


def test_blank_lines_inside_the_list_are_skipped():
    desc = "0:00 Intro\n\n1:00 NVIDIA\nhttps://link.example\n2:00 Gold"
    assert titles(parse_chapters(desc, 300)) == ["Intro", "NVIDIA", "Gold"]


def test_list_stops_when_time_goes_backwards():
    # C2: a second list (here a Hindi copy of the chapters) must not be merged into the first
    desc = "0:00 Intro\n1:00 NVIDIA\n2:00 Gold\n\nहिंदी\n0:00 परिचय\n1:00 एनवीडिया"
    chapters = parse_chapters(desc, 300)
    assert titles(chapters) == ["Intro", "NVIDIA", "Gold"]
    assert chapters[-1].end == 300


@pytest.mark.parametrize(
    ("desc", "duration"),
    [
        (None, 600),
        ("", 600),
        ("Great video on NVIDIA, no timestamps", 600),
        ("0:00 Intro\n1:00 NVIDIA", 600),  # C4: fewer than 3 chapters
        ("1:00 NVIDIA\n2:00 Gold\n3:00 Oil", 600),  # C1: never starts at 0:00
        ("0:00 Intro\n0:05 NVIDIA\n2:00 Gold", 600),  # C4: a 5 s chapter
        ("0:00 Intro\n1:00 NVIDIA\n9:55 Gold", 600),  # C4: last chapter is 5 s long
        ("0:00 Intro\n1:00 NVIDIA\n12:00 Gold", 600),  # C4: starts after the video ends
    ],
)
def test_no_valid_chapter_list(desc, duration):
    assert parse_chapters(desc, duration) == []


def test_chapters_cover_the_whole_video_without_gaps():
    chapters = parse_chapters(AKSHAT_STYLE, 1500)
    assert chapters[0].start == 0
    assert chapters[-1].end == 1500
    assert all(a.end == b.start for a, b in pairwise(chapters))


def test_chapter_round_trips_through_json():
    c = Chapter(105.0, 750.0, "NVIDIA earnings")
    assert Chapter.from_dict(c.to_dict()) == c


# ---------------------------------------------------------------- topics_for_span (S1-S3)

CHAPTERS = [Chapter(0, 100, "Intro"), Chapter(100, 400, "NVIDIA"), Chapter(400, 600, "Gold")]


def test_chunk_inside_one_chapter():
    assert topics_for_span(CHAPTERS, 120, 180) == ["NVIDIA"]


def test_chunk_across_a_boundary_gets_both_most_overlapped_first():
    assert topics_for_span(CHAPTERS, 380, 440) == ["Gold", "NVIDIA"]  # 40 s vs 20 s


def test_a_sliver_of_overlap_does_not_count():
    assert topics_for_span(CHAPTERS, 98, 160) == ["NVIDIA"]  # 2 s of Intro < 3 s


def test_exact_three_seconds_counts():
    assert topics_for_span(CHAPTERS, 97, 160) == ["NVIDIA", "Intro"]


def test_short_chunk_counts_when_fully_inside():
    assert topics_for_span(CHAPTERS, 200, 202) == ["NVIDIA"]  # 2 s chunk, all of it overlaps


def test_tie_goes_to_the_earlier_chapter():
    assert topics_for_span(CHAPTERS, 370, 430) == ["NVIDIA", "Gold"]


def test_duplicate_titles_appear_once():
    chapters = [Chapter(0, 100, "Q&A"), Chapter(100, 200, "NVIDIA"), Chapter(200, 300, "Q&A")]
    assert topics_for_span(chapters, 50, 250) == ["NVIDIA", "Q&A"]


def test_no_chapters_no_topics():
    assert topics_for_span([], 0, 60) == []
