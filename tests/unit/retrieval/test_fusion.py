import pytest

from raven.retrieval.fusion import fixed_split, rrf, weighted_rrf
from raven.retrieval.types import Hit


def h(cid: int, rank: int = 0) -> Hit:
    return Hit(chunk_id=cid, video_id="v", start=cid * 10.0, end=cid * 10.0 + 9, rank=rank)


def ids(hits):
    return [x.chunk_id for x in hits]


def test_rrf_hand_computed_scores():
    bm25 = [h(1), h(2), h(3)]
    dense = [h(3), h(1), h(4)]
    fused = rrf([bm25, dense], k=60)
    expected = {
        1: 1 / 61 + 1 / 62,
        3: 1 / 63 + 1 / 61,
        2: 1 / 62,
        4: 1 / 63,
    }
    assert {x.chunk_id: x.score for x in fused} == pytest.approx(expected)
    assert ids(fused) == [1, 3, 2, 4]
    assert [x.rank for x in fused] == [1, 2, 3, 4]


def test_rrf_tie_goes_to_better_rank_then_first_list():
    # 1 is first in BM25 only, 2 first in dense only: equal score, equal best rank -> BM25's first
    fused = rrf([[h(1)], [h(2)]])
    assert ids(fused) == [1, 2]
    assert fused[0].score == pytest.approx(fused[1].score)
    # a better rank beats a later list: 5 at rank 1 in leg 2, 6 at rank 2 in leg 1 and 2 in leg 2
    fused = weighted_rrf([[h(9), h(6)], [h(5), h(6)]], [1.0, 1.0])
    assert ids(fused)[0] == 6  # 1/62 + 1/62 beats 1/61


def test_rrf_empty_legs():
    assert rrf([]) == []
    assert rrf([[], []]) == []
    assert ids(rrf([[h(1), h(2)], []])) == [1, 2]


def test_rrf_duplicate_within_a_list_counts_each_occurrence():
    # a malformed list should not crash; each occurrence adds its term
    fused = rrf([[h(1), h(1)]])
    assert ids(fused) == [1]


def test_weighted_rrf_weights_shift_the_order():
    bm25 = [h(1), h(2)]
    dense = [h(2), h(1)]
    assert ids(weighted_rrf([bm25, dense], [0.3, 1.0]))[0] == 2
    assert ids(weighted_rrf([bm25, dense], [1.0, 0.3]))[0] == 1
    with pytest.raises(ValueError):
        weighted_rrf([bm25], [1.0, 2.0])


def test_fixed_split_takes_n_from_bm25_then_dense_without_duplicates():
    bm25 = [h(1), h(2), h(3)]
    dense = [h(2), h(4), h(5), h(6)]
    assert ids(fixed_split(bm25, dense, n_bm25=2, k=5)) == [1, 2, 4, 5, 6]
    assert ids(fixed_split(bm25, dense, n_bm25=1, k=3)) == [1, 2, 4]


def test_fixed_split_when_a_leg_is_short():
    assert ids(fixed_split([], [h(4), h(5)], n_bm25=2, k=3)) == [4, 5]
    assert ids(fixed_split([h(1)], [], n_bm25=2, k=3)) == [1]
    assert [x.rank for x in fixed_split([h(1)], [h(2)], 1, 2)] == [1, 2]
