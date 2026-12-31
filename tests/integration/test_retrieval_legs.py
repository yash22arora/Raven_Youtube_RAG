import pytest

from raven.config import EMBEDDING_DIM
from raven.retrieval.legs import bm25, dense
from tests.factories import make_channel, make_chunk, make_video

pytestmark = pytest.mark.integration


def vec(i: int) -> list[float]:
    v = [0.0] * EMBEDDING_DIM
    v[i] = 1.0
    return v


@pytest.fixture
def corpus(db_session):
    video = make_video(db_session, make_channel(db_session))
    other = make_video(db_session, make_channel(db_session))
    a = make_chunk(
        db_session, video, "checking your own cibil score has no impact", 0, 0, 30,
        "pause_v1", vec(0),
    )  # fmt: skip
    b = make_chunk(
        db_session, video, "gold and silver prices over time", 1, 30, 60, "pause_v1", vec(1)
    )
    c = make_chunk(
        db_session, other, "the cibil myth is the biggest myth", 0, 0, 30, "pause_v1", vec(2)
    )
    ignored = make_chunk(
        db_session, video, "cibil cibil cibil", 2, 60, 90, "time_window_v1", vec(0)
    )  # not a preferred chunker: never returned
    return video, other, a, b, c, ignored


def test_bm25_or_query_ranks_matching_chunks(db_session, corpus):
    video, other, a, b, c, ignored = corpus
    hits = bm25(db_session, "What did they say about the cibil myth?", k=10)
    got = [h.chunk_id for h in hits]
    assert c.id in got and a.id in got and b.id not in got and ignored.id not in got
    assert hits[0].chunk_id == c.id  # matches both "cibil" and "myth"
    assert [h.rank for h in hits] == [1, 2]
    assert hits[0].video_id == other.youtube_video_id


def test_bm25_without_usable_terms_is_empty(db_session, corpus):
    assert bm25(db_session, "what is the", k=5) == []


def test_bm25_video_filter(db_session, corpus):
    video, *_ = corpus
    hits = bm25(db_session, "cibil", k=10, video_ids=[video.youtube_video_id])
    assert {h.video_id for h in hits} == {video.youtube_video_id}


def test_dense_orders_by_cosine_and_uses_preferred_chunks(db_session, corpus):
    _, _, a, b, c, ignored = corpus
    hits = dense(db_session, vec(2), k=3)
    assert [h.chunk_id for h in hits] == [c.id, a.id, b.id][: len(hits)]
    assert hits[0].score == pytest.approx(1.0)
    assert ignored.id not in {h.chunk_id for h in hits}
    assert [h.rank for h in hits] == [1, 2, 3]
