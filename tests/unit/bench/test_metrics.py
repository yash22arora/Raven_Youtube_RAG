"""Benchmark metrics. Every expected number below is worked out by hand in the comments."""

import pytest

from raven.bench.metrics import (
    GoldSpan,
    RankedChunk,
    aggregate,
    covered_seconds,
    is_relevant,
    overlap_seconds,
    score_question,
)


def chunk(cid: int, video: str, start: float, end: float, tokens: int = 100) -> RankedChunk:
    return RankedChunk(chunk_id=cid, video_id=video, start=start, end=end, tokens=tokens)


# --- relevance ---------------------------------------------------------------------------


def test_overlap_seconds():
    assert overlap_seconds(0, 10, 5, 20) == 5
    assert overlap_seconds(0, 10, 10, 20) == 0  # touching is not overlapping
    assert overlap_seconds(0, 10, 20, 30) == 0


def test_a_chunk_is_relevant_if_it_holds_at_least_3_seconds_of_the_answer():
    gold = [GoldSpan("A", 100, 110)]
    assert not is_relevant(chunk(1, "A", 90, 102), gold)  # 2 s of the answer
    assert is_relevant(chunk(1, "A", 90, 103), gold)  # 3 s
    assert not is_relevant(chunk(1, "B", 90, 120), gold)  # right time, wrong video


def test_a_very_short_answer_only_needs_to_be_fully_inside():
    gold = [GoldSpan("A", 100, 102)]  # a 2-second answer can't give 3 s of overlap
    assert is_relevant(chunk(1, "A", 95, 105), gold)


def test_covered_seconds_never_double_counts_overlapping_chunks():
    gold = [GoldSpan("A", 15, 35)]
    chunks = [chunk(1, "A", 10, 30), chunk(2, "A", 20, 40)]  # they overlap each other
    assert covered_seconds(chunks, gold) == 20  # all of 15-35, counted once


def test_covered_seconds_handles_several_spans_and_videos():
    gold = [GoldSpan("A", 0, 10), GoldSpan("B", 50, 70)]
    chunks = [chunk(1, "A", 5, 20), chunk(2, "B", 60, 90), chunk(3, "C", 0, 100)]
    assert covered_seconds(chunks, gold) == 5 + 10


# --- per-question scores -----------------------------------------------------------------

# Answer: video A, 100-160 s (60 s). This chunker cut it into three relevant chunks.
GOLD = [GoldSpan("A", 100, 160)]
C1, C2, C3 = chunk(1, "A", 90, 120), chunk(2, "A", 115, 150), chunk(3, "A", 145, 175)
POOL = [chunk(0, "A", 0, 90), C1, C2, C3, chunk(4, "A", 175, 200)]  # all of A's chunks
X, Y, Z = chunk(10, "B", 0, 30), chunk(11, "B", 30, 60), chunk(12, "C", 0, 30)
RANKED = [X, C2, Y, C1, Z, C3]


def test_scores_when_the_answer_is_split_across_several_chunks():
    s = score_question(RANKED, POOL, GOLD, k=5)
    assert s.relevant_total == 3
    assert s.hit_at_k == 1.0
    assert s.mrr == pytest.approx(1 / 2)  # first relevant chunk is at rank 2
    assert s.recall_at_k == pytest.approx(2 / 3)  # C2 and C1 in the top 5, C3 at rank 6
    # Average precision: relevant at ranks 2 and 4 -> (1/2 + 2/4) / min(3 relevant, k=5)
    assert s.map_at_k == pytest.approx((1 / 2 + 2 / 4) / 3)
    # C1 u C2 = 90-150, which covers 100-150 of the 100-160 answer
    assert s.coverage_at_k == pytest.approx(50 / 60)
    assert s.tokens_at_k == 500


def test_ap_divides_by_k_when_there_are_more_relevant_chunks_than_k():
    # 3 relevant chunks but k=2: a perfect top 2 must score 1.0, not 2/3.
    s = score_question([C1, C2, X], POOL, GOLD, k=2)
    assert s.map_at_k == pytest.approx(1.0)
    assert s.recall_at_k == pytest.approx(2 / 3)


def test_nothing_relevant_retrieved_scores_zero():
    s = score_question([X, Y, Z], POOL, GOLD, k=3)
    assert (s.hit_at_k, s.mrr, s.recall_at_k, s.map_at_k, s.coverage_at_k) == (0, 0, 0, 0, 0)


def test_mrr_looks_past_k():
    s = score_question(RANKED, POOL, GOLD, k=1)  # rank 2 is outside the top 1...
    assert s.hit_at_k == 0.0
    assert s.mrr == pytest.approx(1 / 2)  # ...but MRR still sees it


def test_coverage_at_token_budget_stops_before_the_chunk_that_does_not_fit():
    ranked = [chunk(1, "A", 100, 130, tokens=300), chunk(2, "A", 130, 160, tokens=600)]
    s = score_question(ranked, ranked, GOLD, k=5, token_budget=800)
    # Only the first chunk fits in 800 tokens (300 + 600 > 800): 30 of 60 seconds
    assert s.coverage_at_budget == pytest.approx(0.5)


def test_gold_that_no_chunk_overlaps_is_a_data_error():
    with pytest.raises(ValueError, match="no chunk"):
        score_question([X], [X, Y], GOLD, k=5)


def test_aggregate_is_the_mean_of_each_metric():
    a = score_question([C1, X], POOL, GOLD, k=2)  # hit
    b = score_question([X, Y], POOL, GOLD, k=2)  # miss
    agg = aggregate([a, b])
    assert agg["hit_at_k"] == pytest.approx(0.5)
    assert agg["mrr"] == pytest.approx(0.5)
    assert agg["questions"] == 2


# --- speaker purity -----------------------------------------------------------------------


def _rc(start, end, video="v"):
    from raven.bench.metrics import RankedChunk

    return RankedChunk(chunk_id=1, video_id=video, start=start, end=end, tokens=10)


def test_purity_is_the_named_speakers_share_of_spoken_seconds():
    from raven.bench.metrics import speaker_purity

    turns = {"v": [(0.0, 30.0, "Nikhil"), (30.0, 40.0, "Nikesh")]}
    assert speaker_purity([_rc(20.0, 40.0)], turns, "Nikesh") == 0.5


def test_purity_ignores_silence_and_pools_seconds_across_chunks():
    from raven.bench.metrics import speaker_purity

    turns = {"v": [(0.0, 10.0, "A"), (20.0, 30.0, "B")]}  # 10-20 s is silence
    # chunk 1: 10 s of A; chunk 2: 5 s of A + 10 s of B -> A = 15 / 25
    assert speaker_purity([_rc(0.0, 20.0), _rc(5.0, 30.0)], turns, "A") == 15 / 25


def test_purity_is_none_without_chunks_or_turns():
    from raven.bench.metrics import speaker_purity

    assert speaker_purity([], {"v": [(0.0, 5.0, "A")]}, "A") is None
    assert speaker_purity([_rc(0.0, 5.0, video="other")], {"v": [(0.0, 5.0, "A")]}, "A") is None


def test_purity_counts_overlapping_speech_once_per_speaker():
    from raven.bench.metrics import speaker_purity

    # both talk over 5-10 s: A has 10 s, B has 5 s of the 15 spoken speaker-seconds
    turns = {"v": [(0.0, 10.0, "A"), (5.0, 10.0, "B")]}
    assert speaker_purity([_rc(0.0, 10.0)], turns, "A") == 10 / 15
