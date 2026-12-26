"""Question turns (step 2f). Rules in raven/speakers/questions.py."""

import json

import pytest

from raven.ingest.types import Segment
from raven.speakers.exchanges import speaker_runs
from raven.speakers.questions import (
    Label,
    find_candidates,
    llm_label,
    reads_like_question,
    rule_label,
    score_labels,
)
from raven.speakers.turns import Turn

N, G, B = "Nikhil Kamath", "Nikesh Arora", "Badshah"


def seg(text, start, duration):
    return Segment(text, start, duration)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("So why did you leave Google?", True),
        ("What do you think about relationships", True),  # captions often drop the "?"
        ("Aaj kis ladki ko date kar rahe ho", True),  # Hinglish question word
        ("Tell me about your first job.", True),  # a prompt
        ("I think it worked out well.", False),
        ("", False),
    ],
)
def test_reads_like_question(text, expected):
    assert reads_like_question(text) is expected


def test_a_short_turn_that_reads_like_a_question_is_not_swallowed_as_an_interjection():
    # Q2: "Why?" between two parts of an answer is a follow-up, not a back-channel "Right."
    turns = [Turn(0, 20, G), Turn(20, 21, N), Turn(21, 40, G), Turn(40, 41, N), Turn(41, 60, G)]
    segs = [seg("Long answer", 0, 20), seg("Why?", 20, 1), seg("Because", 21, 19)]
    segs += [seg("Right.", 40, 1), seg("more", 41, 19)]
    runs = speaker_runs(turns, keep_short=lambda t: reads_like_question(_text(segs, t)))
    speakers = [r.speaker for r in runs if r is not None]
    assert speakers == [G, N, G]  # "Why?" kept, "Right." absorbed


def _text(segs, t):
    return " ".join(s.text for s in segs if t.start <= s.start + s.duration / 2 < t.end)


def test_candidates_are_hand_offs_to_someone_who_then_talks_for_a_while():
    turns = [Turn(0, 4, N), Turn(4, 30, G), Turn(30, 32, B), Turn(32, 32.5, N), Turn(32.5, 34, G)]
    segs = [seg("What's next?", 0, 4), seg("A long answer", 4, 26), seg("Nice", 30, 2)]
    segs += [seg("ok", 32, 0.5), seg("yes", 32.5, 1.5)]
    cands = find_candidates(turns, segs)
    # Q1: the others talk until N speaks again: G 26 s + B 2 s. Every other hand-off is
    # answered for under MIN_ANSWER_SECONDS before its speaker is back (or the episode ends).
    assert [(c.speaker, c.start, c.end, c.answerers) for c in cands] == [(N, 0, 4, (G, B))]
    assert cands[0].text == "What's next?"


def test_candidates_skip_role_voices():
    turns = [Turn(0, 10, "Narrator"), Turn(10, 40, G)]
    assert find_candidates(turns, [seg("Welcome", 0, 10), seg("Hi", 10, 30)]) == []


def test_rule_label_uses_the_text_only():
    turns = [Turn(0, 4, N), Turn(4, 30, G), Turn(30, 34, N), Turn(34, 60, G)]
    segs = [seg("Why?", 0, 4), seg("Because", 4, 26), seg("Interesting.", 30, 4), seg("x", 34, 26)]
    a, b = [c for c in find_candidates(turns, segs) if c.speaker == N]
    assert rule_label(a) == Label(True, "qa", "rules")
    assert rule_label(b) == Label(False, "none", "rules")


def test_llm_label_reads_a_speaker_tagged_passage_and_never_picks_the_asker():
    turns = [Turn(0, 4, N), Turn(4, 30, G)]
    segs = [seg("It says you met your wife only twice.", 0, 4), seg("Twice, yes.", 4, 26)]
    (cand,) = find_candidates(turns, segs)
    seen = {}

    def fake_model(system, user):
        seen["system"], seen["user"] = system, user
        return {"question": True, "kind": "leading", "confidence": 0.8, "asker": "Nikesh Arora"}

    label = llm_label(cand, segs, turns, fake_model)
    assert label == Label(True, "leading", "llm", 0.8)
    # Q4: the asker is always the candidate turn's diarized speaker; the model's guess is ignored
    assert "[Nikhil Kamath] It says you met your wife only twice." in seen["user"]
    assert "[Nikesh Arora] Twice, yes." in seen["user"]
    assert "challenge" in seen["system"]


def test_llm_label_falls_back_to_unknown_on_a_bad_answer():
    turns = [Turn(0, 4, N), Turn(4, 30, G)]
    segs = [seg("Hm", 0, 4), seg("ok", 4, 26)]
    (cand,) = find_candidates(turns, segs)
    label = llm_label(cand, segs, turns, lambda s, u: {"question": "maybe", "kind": "odd"})
    assert label == Label(False, "none", "llm", None)


def test_score_labels_matches_gold_turns_by_speaker_and_end_time():
    gold = [
        {"start": 0, "end": 4, "label": N, "question": True, "question_kind": "qa"},
        {"start": 4, "end": 30, "label": G},
        {"start": 30, "end": 34, "label": N, "question": True, "question_kind": "leading"},
        {"start": 34, "end": 60, "label": G},
        {"start": 60, "end": 62, "label": N},  # last turn: nobody follows, not a candidate
    ]
    turns = [Turn(t["start"], t["end"], t["label"]) for t in gold]
    segs = [seg("Why?", 0, 4), seg("x", 4, 26), seg("Agreed?", 30, 4), seg("y", 34, 26)]
    by_start = {0: Label(True, "qa", "llm"), 4: Label(False, "none", "llm")}
    by_start[30] = Label(True, "challenge", "llm")
    pairs = [(c, by_start[c.start]) for c in find_candidates(turns, segs)]
    s = score_labels(pairs, gold)
    assert (s.tp, s.fp, s.fn) == (2, 0, 0)
    assert s.kind_correct == 1 and s.kind_total == 2
    assert s.claim_correct == 2  # leading vs challenge both count as a "claim" question


def test_score_counts_a_gold_question_with_no_candidate_as_missed():
    gold = [
        {"start": 0, "end": 4, "label": N, "question": True},
        {"start": 4, "end": 5, "label": G},
    ]
    s = score_labels([], gold)
    assert (s.tp, s.fp, s.fn) == (0, 0, 1)
    assert json.loads(json.dumps(s.as_dict()))["recall"] == 0.0


def test_skip_low_leaves_low_confidence_gold_out_of_the_score():
    gold = [
        {"start": 0, "end": 4, "label": N, "question": True, "question_confidence": "low"},
        {"start": 4, "end": 30, "label": G},
    ]
    turns = [Turn(0, 4, N), Turn(4, 30, G)]
    pairs = [(c, Label(False, "none", "rules")) for c in find_candidates(turns, [])]
    assert score_labels(pairs, gold).fn == 1
    assert (score_labels(pairs, gold, skip_low=True).fn, score_labels(pairs, gold).tp) == (0, 0)


def test_a_long_turn_is_a_question_only_if_its_ending_reads_like_one():
    # Q5: the model tends to call the end of a long answer a "question" when someone else
    # then talks. A turn longer than MAX_QUESTION_SECONDS (the 2e rule R6, 45 s) needs a
    # question in how it ends.
    turns = [Turn(0, 60, G), Turn(60, 90, N), Turn(90, 150, G), Turn(150, 180, N)]
    segs = [seg("A long answer. That's what I think.", 0, 60), seg("ok", 60, 30)]
    segs += [seg("A long answer. So what would you do?", 90, 60), seg("ok", 150, 30)]
    a, b = [c for c in find_candidates(turns, segs) if c.speaker == G]
    always_yes = lambda s, u: {"question": True, "kind": "follow_up", "confidence": 0.9}  # noqa: E731
    assert llm_label(a, segs, turns, always_yes) == Label(False, "none", "llm", 0.9)
    assert llm_label(b, segs, turns, always_yes) == Label(True, "follow_up", "llm", 0.9)


def test_exchanges_from_labels_use_whoever_asked():
    from raven.speakers.exchanges import Exchange
    from raven.speakers.questions import exchanges_from_labels

    turns = [Turn(0, 4, N), Turn(4, 30, G), Turn(30, 34, G), Turn(34, 36, B), Turn(36, 70, N)]
    segs = [seg("Why?", 0, 4), seg("Because.", 4, 26), seg("And you, Badshah?", 30, 4)]
    segs += [seg("Sure.", 34, 2), seg("Long reply", 36, 34)]
    cands = find_candidates(turns, segs)
    labels = {c.start: rule_label(c) for c in cands}
    found = exchanges_from_labels([(c, labels[c.start]) for c in cands])
    # Q6: N asks G; G's run ends with a question, so N's exchange ends with that run and G's
    # exchange starts: the asker is always the speaker of the question run
    assert found[0] == Exchange(0, 34, 0, 4, N, (G,), "qa", "rules", None)
    assert found[1].asker == G and found[1].answerers == (B, N)


def test_a_long_turn_ending_in_a_self_answered_question_is_not_a_question():
    # Q5 looks at the LAST sentence: "Then what is the differentiation? The differentiation is
    # solving the unknown problem." is a monologue answering itself.
    turns = [Turn(0, 60, G), Turn(60, 90, N)]
    segs = [seg("So what is the difference? The difference is the problem.", 0, 60)]
    segs += [seg("ok", 60, 30)]
    (c,) = [c for c in find_candidates(turns, segs) if c.speaker == G]
    always_yes = lambda s, u: {"question": True, "kind": "qa", "confidence": 0.9}  # noqa: E731
    assert llm_label(c, segs, turns, always_yes).question is False
