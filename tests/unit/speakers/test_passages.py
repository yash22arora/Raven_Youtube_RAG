from raven.ingest.types import Segment
from raven.speakers.passages import render_passage


def seg(text, start, duration=2.0):
    return Segment(text=text, start=start, duration=duration)


def test_consecutive_segments_of_one_speaker_become_one_line():
    p = render_passage(
        [seg("So what do", 0), seg("you think?", 2), seg("I think it works.", 4, 6)],
        ["Nikhil Kamath", "Nikhil Kamath", "Nikesh Arora"],
    )
    assert p.lines == ["[Nikhil Kamath] So what do you think?", "[Nikesh Arora] I think it works."]


def test_cross_talk_stays_inline_with_its_words_kept():
    # "Right." between two parts of Nikesh's answer is kept (a short yes/no can be the whole
    # stance), but inline, so the passage still reads as one answer.
    p = render_passage(
        [seg("It started in 2018", 0, 5), seg("Right.", 5, 1), seg("and grew fast.", 6, 4)],
        ["Nikesh Arora", "Nikhil Kamath", "Nikesh Arora"],
    )
    assert p.lines == ["[Nikesh Arora] It started in 2018 (Nikhil Kamath: Right.) and grew fast."]


def test_a_short_turn_with_more_than_a_few_words_is_not_cross_talk():
    p = render_passage(
        [
            seg("Long answer.", 0, 8),
            seg("Why did you leave Google?", 8, 1.5),
            seg("Money.", 9.5, 3),
        ],
        ["Nikesh Arora", "Nikhil Kamath", "Nikesh Arora"],
    )
    assert len(p.lines) == 3
    assert p.lines[1] == "[Nikhil Kamath] Why did you leave Google?"


def test_header_names_the_main_speaker_and_everyone_involved():
    p = render_passage(
        [
            seg("Question?", 0, 2),
            seg("A long answer here.", 2, 6),
            seg("Hm.", 8, 1),
            seg("x", 9, 1),
        ],
        ["Nikhil Kamath", "Nikesh Arora", None, "Nikesh Arora"],
    )
    assert p.main_speaker == "Nikesh Arora"
    assert p.speakers == (("Nikesh Arora", 0.7), ("Nikhil Kamath", 0.2), ("unknown", 0.1))
    assert p.header == "Speakers: Nikesh Arora (main, 70%), Nikhil Kamath (20%), unknown (10%)"
    assert p.text.startswith(p.header + "\n")


def test_unlabelled_segments_are_shown_as_unknown_never_guessed():
    p = render_passage([seg("music", 0), seg("Hello.", 2)], [None, "Nikhil Kamath"])
    assert p.lines[0] == "[unknown] music"


def test_empty_passage():
    p = render_passage([], [])
    assert p.lines == [] and p.main_speaker is None and p.text == ""
