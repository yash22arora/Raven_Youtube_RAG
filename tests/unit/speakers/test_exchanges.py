"""Exchanges (question + answer). Rules in raven/speakers/exchanges.py."""

from raven.speakers.exchanges import (
    Exchange,
    find_exchanges,
    is_role,
    pick_host,
    speaker_runs,
)
from raven.speakers.turns import Turn

N, G, H = "Nikhil Kamath", "Nikesh Arora", "Harari"


def test_simple_question_and_answer():
    turns = [Turn(0, 5, N), Turn(5.5, 60, G), Turn(61, 66, N), Turn(66.5, 90, G)]
    assert find_exchanges(turns) == [
        Exchange(0, 60, 0, 5, N, (G,)),
        Exchange(61, 90, 61, 66, N, (G,)),
    ]


def test_interjection_does_not_split_the_answer():
    turns = [Turn(0, 5, N), Turn(6, 30, G), Turn(30.2, 31, N), Turn(31.2, 60, G)]  # "Hm."
    assert find_exchanges(turns, host=N) == [Exchange(0, 60, 0, 5, N, (G,))]


def test_short_turn_not_between_the_same_speaker_is_kept():
    runs = speaker_runs([Turn(0, 10, G), Turn(10.2, 11, N), Turn(11.5, 20, H)])
    assert [r.speaker for r in runs] == [G, N, H]


def test_long_host_turn_is_not_a_question():
    turns = [Turn(0, 50, N), Turn(51, 80, G), Turn(81, 85, N), Turn(86, 100, G)]
    assert find_exchanges(turns, host=N) == [Exchange(81, 100, 81, 85, N, (G,))]


def test_narrator_ends_an_exchange_and_is_never_a_speaker():
    turns = [Turn(0, 5, N), Turn(6, 30, G), Turn(31, 40, "AI Narrator"), Turn(41, 60, G)]
    assert find_exchanges(turns, host=N) == [Exchange(0, 30, 0, 5, N, (G,))]
    assert all(r is None or not is_role(r.speaker) for r in speaker_runs(turns))


def test_compilation_answerers_in_order():
    # host asks, two clips from different guests answer before the host speaks again
    turns = [Turn(0, 5, N), Turn(6, 30, G), Turn(31, 50, H), Turn(51, 55, N), Turn(56, 70, H)]
    got = find_exchanges(turns, host=N)
    assert got[0] == Exchange(0, 50, 0, 5, N, (G, H))
    assert got[1] == Exchange(51, 70, 51, 55, N, (H,))


def test_host_is_who_hands_the_floor_over():
    turns = [Turn(0, 5, N), Turn(6, 60, G), Turn(61, 66, N), Turn(67, 90, H), Turn(91, 95, N)]
    assert pick_host(speaker_runs(turns)) == N


def test_host_found_even_when_the_guest_has_more_runs():
    # pyannote cuts a long answer into many runs around the host's 2 s "right, right"
    turns = []
    t = 0.0
    for _ in range(6):
        turns += [Turn(t, t + 40, G), Turn(t + 40, t + 42, N)]
        t += 42
    turns += [Turn(t, t + 5, N), Turn(t + 6, t + 60, G)]
    runs = speaker_runs(turns)
    assert sum(r.speaker == G for r in runs) > sum(r.speaker == N for r in runs)
    assert pick_host(runs) == N


def test_channel_name_wins():
    turns = [Turn(0, 5, G), Turn(6, 60, N)]
    assert pick_host(speaker_runs(turns), preferred=["Nikhil Kamath Clips"]) == N


def test_a_guest_cut_into_tiny_fragments_is_not_the_host():
    # many 1-2 s fragments of a guest (pyannote noise) vs the real host's questions
    turns = [Turn(0, 5, N), Turn(6, 60, G)]
    t = 61.0
    for _ in range(8):
        turns += [Turn(t, t + 1.5, H), Turn(t + 2, t + 4, G)]
        t += 5
    turns += [Turn(t, t + 6, N), Turn(t + 7, t + 70, G)]
    assert pick_host(speaker_runs(turns)) == N


def test_host_tie_goes_to_who_spoke_first():
    assert pick_host(speaker_runs([Turn(0, 10, G), Turn(11, 21, N)])) == G


def test_question_with_no_answer_is_not_an_exchange():
    assert find_exchanges([Turn(0, 5, N)], host=N) == []
    assert find_exchanges([], host=N) == []


def test_roles():
    assert is_role("Narrator") and is_role("AI Narrator") and not is_role("Nikhil Kamath")


# --- R7: conversation cuts (compilations) --------------------------------------------------


def test_a_cut_ends_a_run_and_any_exchange_across_it():
    from raven.speakers.exchanges import conversation_cuts

    # clip 1: N asks G; clip 2 (new chapter at 60 s): H talks. Without the cut H's monologue
    # would be the end of N's exchange with G.
    turns = [Turn(0, 5, N), Turn(5, 55, G), Turn(60, 120, H), Turn(120, 125, N), Turn(125, 180, H)]
    chapters = [{"start": 0, "end": 60, "title": "a"}, {"start": 60, "end": 180, "title": "b"}]
    cuts = conversation_cuts(chapters, turns)
    assert cuts == [60]
    found = find_exchanges(turns, host=N, cuts=cuts)
    assert [(e.start, e.end, e.answerers) for e in found] == [(0, 55, (G,)), (120, 180, (H,))]


def test_a_chapter_change_with_the_same_people_is_not_a_cut():
    from raven.speakers.exchanges import conversation_cuts

    # an interview's topic chapters: same two people on both sides, so no cut (an answer may
    # run across a chapter start)
    turns = [Turn(0, 5, N), Turn(5, 70, G), Turn(70, 75, N), Turn(75, 130, G)]
    chapters = [{"start": 0, "end": 60, "title": "a"}, {"start": 60, "end": 130, "title": "b"}]
    assert conversation_cuts(chapters, turns) == []


def test_a_turn_across_a_cut_is_split_there():
    runs = speaker_runs([Turn(0, 100, G)], cuts=[40])
    assert runs == [speaker_runs([Turn(0, 40, G)])[0], None, speaker_runs([Turn(40, 100, G)])[0]]


def test_a_short_turn_inside_another_speakers_turn_does_not_start_a_run():
    # R2b: overlapped speech. Badshah laughs (0.1 s) while Nikhil is still asking; without the
    # rule Badshah's run would start there and swallow the end of Nikhil's question.
    turns = [Turn(301.8, 307.7, N), Turn(304.5, 304.6, G), Turn(307.7, 340.0, G)]
    runs = speaker_runs(turns)
    assert [(r.speaker, r.start) for r in runs] == [(N, 301.8), (G, 307.7)]


def test_a_long_overlap_is_still_its_own_run():
    turns = [Turn(0, 60, N), Turn(10, 20, G), Turn(60, 90, G)]
    assert [r.speaker for r in speaker_runs(turns)][:2] == [N, G]
