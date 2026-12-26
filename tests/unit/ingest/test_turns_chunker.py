"""turns_v1 chunker. Rules in raven/ingest/chunking/turns.py."""

from itertools import pairwise

from raven.ingest.chunking.turns import TurnsChunker
from raven.ingest.types import Segment

N, G, H = "Nikhil Kamath", "Nikesh Arora", "Harari"


def segs(*spec):
    """spec: (start, duration, text) triples."""
    return [Segment(t, s, d) for s, d, t in spec]


def spans(chunks):
    return [(c.first_segment, c.last_segment) for c in chunks]


def chunker(**kw):
    return TurnsChunker(max_tokens=kw.pop("max_tokens", 50), **kw)


def test_speaker_change_ends_a_chunk():
    s = segs((0, 5, "guest one talks"), (5, 5, "and more"), (10, 5, "other guest"), (15, 5, "too"))
    got = chunker().chunk_with_speakers(s, [G, G, H, H], host=N)
    assert spans(got) == [(0, 1), (2, 3)]


def test_question_shares_a_chunk_with_the_start_of_its_answer():
    s = segs((0, 4, "can you explain?"), (4, 5, "well the thing is"), (9, 5, "it works"))
    got = chunker().chunk_with_speakers(s, [N, G, G], host=N)
    assert spans(got) == [(0, 2)]
    assert got[0].context is None  # the question is in the chunk itself


def test_long_answer_parts_carry_the_question_as_context():
    words = " ".join(["word"] * 20)
    s = segs((0, 4, "what is a moat?"), *[(4 + 5 * i, 5, words) for i in range(5)])
    got = chunker(max_tokens=45).chunk_with_speakers(s, [N] + [G] * 5, host=N)
    assert len(got) > 1
    assert got[0].context is None and got[0].first_segment == 0
    assert all(c.context == "Q (Nikhil Kamath): what is a moat?" for c in got[1:])


def test_other_answerers_in_the_same_exchange_get_the_question_too():
    # compilation: host asks, two guests answer before the host speaks again
    s = segs((0, 4, "is ai overvalued?"), (4, 5, "guest one"), (9, 5, "guest two"))
    got = chunker().chunk_with_speakers(s, [N, G, H], host=N)
    assert spans(got) == [(0, 1), (2, 2)]
    assert got[1].context == "Q (Nikhil Kamath): is ai overvalued?"


def test_interjection_does_not_split_an_answer():
    s = segs((0, 4, "q?"), (4, 5, "answer starts"), (9.1, 0.8, "hm."), (10, 5, "answer goes on"))
    got = chunker().chunk_with_speakers(s, [N, G, N, G], host=N)
    assert spans(got) == [(0, 3)]


def test_long_host_turn_is_not_a_question():
    s = segs((0, 50, "a long host monologue"), (50, 5, "guest replies"))
    got = chunker().chunk_with_speakers(s, [N, G], host=N)
    assert spans(got) == [(0, 0), (1, 1)]
    assert got[1].context is None


def test_narrator_ends_the_exchange():
    s = segs((0, 4, "q?"), (4, 5, "a"), (9, 5, "narration"), (14, 5, "same guest again"))
    got = chunker().chunk_with_speakers(s, [N, G, "Narrator", G], host=N)
    assert spans(got) == [(0, 1), (2, 2), (3, 3)]
    assert got[1].context is None and got[2].context is None


def test_unlabelled_segments_take_the_previous_speaker():
    s = segs((0, 5, "a"), (5, 5, "b"), (10, 5, "c"))
    got = chunker().chunk_with_speakers(s, [None, G, None], host=N)
    assert spans(got) == [(0, 2)]


def test_no_speakers_is_pause_rules_without_overlap():
    words = " ".join(["word"] * 20)
    s = segs(*[(5 * i, 5, words + ".") for i in range(6)])
    c = chunker(max_tokens=45)
    with_none = c.chunk_with_speakers(s, [None] * 6)
    assert spans(with_none) == spans(c.chunk(s))
    assert all(a.last_segment < b.first_segment for a, b in pairwise(with_none))


def test_text_and_times_come_from_the_segments():
    s = segs((1.5, 2, "q?"), (3.5, 4, "answer."))
    (c,) = chunker().chunk_with_speakers(s, [N, G], host=N)
    assert (c.text, c.start_seconds, c.end_seconds) == ("q? answer.", 1.5, 7.5)


# --- T3': question spans from stored exchanges (2f: anyone can ask) ------------------------


def test_a_guest_question_from_the_exchanges_binds_to_the_hosts_answer():
    s = segs((0, 5, "Ranbir talks"), (5, 3, "Will you get married?"), (8, 5, "I don't see it."))
    s += segs((13, 5, "I change every year."))
    labels = [G, G, N, N]  # G asks N (the host answers)
    got = chunker(max_tokens=12).chunk_with_speakers(s, labels, host=N, questions=[(5.0, 8.0, G)])
    # the guest's run ending in the question shares a chunk with the start of the host's answer
    assert spans(got)[0] == (0, 2)
    # later parts of the answer carry the guest's question as context
    assert got[1].context == "Q (Nikesh Arora): Ranbir talks Will you get married?"


def test_with_question_spans_a_host_run_not_among_them_is_not_bound():
    s = segs((0, 3, "Interesting."), (3, 5, "guest speaks"), (8, 5, "and on"))
    got = chunker().chunk_with_speakers(s, [N, G, G], host=N, questions=[])
    # an empty list means "exchanges were built and none is here": no host-rule fallback
    assert spans(got) == [(0, 0), (1, 2)]


def test_without_question_spans_the_host_rule_still_applies():
    s = segs((0, 3, "So why?"), (3, 5, "because"), (8, 5, "and on"))
    got = chunker().chunk_with_speakers(s, [N, G, G], host=N)
    assert spans(got)[0][0] == 0 and spans(got)[0][1] >= 1
