"""The schema invariants the rest of the pipeline relies on."""

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError

from raven.config import EMBEDDING_DIM
from raven.models import ChunkClaim, TranscriptChunk, Video
from tests.factories import make_channel, make_chunk, make_video

pytestmark = pytest.mark.integration


def test_pgvector_installed_and_embedding_dim_matches_config(db_session):
    assert (
        db_session.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).scalar_one()
        == 1
    )
    # pgvector stores the declared dimension in atttypmod
    dim = db_session.execute(
        text(
            "SELECT atttypmod FROM pg_attribute "
            "WHERE attrelid = 'transcript_chunks'::regclass AND attname = 'embedding'"
        )
    ).scalar_one()
    assert dim == EMBEDDING_DIM


def test_full_text_column_is_generated_and_keeps_hinglish_words(db_session):
    video = make_video(db_session, make_channel(db_session))
    chunk = make_chunk(db_session, video, text="NVDA ka valuation abhi bahut high hai")

    def matches(term: str) -> bool:
        return (
            db_session.execute(
                select(TranscriptChunk.id).where(
                    TranscriptChunk.id == chunk.id,
                    TranscriptChunk.text_search.op("@@")(text(f"to_tsquery('simple', '{term}')")),
                )
            ).first()
            is not None
        )

    assert matches("nvda")  # lowercased ticker
    # romanised Hindi survives (an English stemmer/stopword list could drop or mangle it)
    assert matches("bahut")
    assert not matches("microsoft")


def test_nearest_neighbour_search_returns_closest_embedding(db_session):
    video = make_video(db_session, make_channel(db_session))
    a = [1.0] + [0.0] * (EMBEDDING_DIM - 1)
    b = [0.0, 1.0] + [0.0] * (EMBEDDING_DIM - 2)
    chunk_a = make_chunk(db_session, video, chunk_index=0, embedding=a)
    make_chunk(db_session, video, chunk_index=1, embedding=b)

    nearest = db_session.execute(
        select(TranscriptChunk.id)
        .where(TranscriptChunk.video_id == video.id)
        .order_by(TranscriptChunk.embedding.cosine_distance(a))
        .limit(1)
    ).scalar_one()
    assert nearest == chunk_a.id


def test_chunk_cannot_end_before_it_starts(db_session):
    video = make_video(db_session, make_channel(db_session))
    with pytest.raises(IntegrityError):
        make_chunk(db_session, video, start=40.0, end=10.0)


def test_same_index_is_allowed_across_chunkers_but_not_within_one(db_session):
    video = make_video(db_session, make_channel(db_session))
    make_chunk(db_session, video, chunk_index=0, chunker="time_window_v1")
    make_chunk(db_session, video, chunk_index=0, chunker="sentence_v1")  # fine: other strategy
    with pytest.raises(IntegrityError):
        make_chunk(db_session, video, chunk_index=0, chunker="time_window_v1")


def test_claim_stance_must_be_a_known_value(db_session):
    video = make_video(db_session, make_channel(db_session))
    chunk = make_chunk(db_session, video)
    db_session.add(ChunkClaim(chunk_id=chunk.id, entity="NVIDIA", stance="to_the_moon", claim="x"))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_deleting_a_video_removes_its_chunks(db_session):
    # Re-ingesting a video = delete + insert, so orphaned chunks must not survive.
    video = make_video(db_session, make_channel(db_session))
    make_chunk(db_session, video)
    db_session.execute(delete(Video).where(Video.id == video.id))
    remaining = db_session.execute(
        select(TranscriptChunk).where(TranscriptChunk.video_id == video.id)
    ).all()
    assert remaining == []


def test_chapter_columns_default_to_unparsed_and_no_topics(db_session):
    video = make_video(db_session, make_channel(db_session))
    chunk = make_chunk(db_session, video)
    db_session.refresh(video)
    db_session.refresh(chunk)
    assert video.chapters is None  # NULL = not parsed yet
    assert video.chapters_source is None  # NULL = YouTube not asked yet
    assert chunk.topics == []


def test_topics_are_indexed_for_array_filters(db_session):
    indexdef = db_session.execute(
        text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_transcript_chunks_topics'")
    ).scalar_one()
    assert "USING gin" in indexdef
    video = make_video(db_session, make_channel(db_session))
    tagged = make_chunk(db_session, video, chunk_index=0)
    make_chunk(db_session, video, chunk_index=1)
    tagged.topics = ["NVIDIA", "Gold"]
    db_session.flush()
    found = db_session.scalars(
        select(TranscriptChunk.id).where(TranscriptChunk.topics.contains(["NVIDIA"]))
    ).all()
    assert found == [tagged.id]
