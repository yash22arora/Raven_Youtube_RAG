"""The schema invariants the rest of the pipeline relies on."""

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError

from raven.config import EMBEDDING_DIM
from raven.models import (
    ChunkClaim,
    Diarization,
    ExchangeRow,
    Person,
    TranscriptChunk,
    Video,
    VideoSpeaker,
)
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


def test_speakers_are_indexed_for_array_filters(db_session):
    indexdef = db_session.execute(
        text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_transcript_chunks_speakers'")
    ).scalar_one()
    assert "USING gin" in indexdef
    video = make_video(db_session, make_channel(db_session))
    named = make_chunk(db_session, video, chunk_index=0)
    other = make_chunk(db_session, video, chunk_index=1)
    db_session.refresh(other)
    assert other.speakers == []  # default
    named.speakers = ["Nikhil Kamath", "Guest"]
    db_session.flush()
    found = db_session.scalars(
        select(TranscriptChunk.id).where(TranscriptChunk.speakers.contains(["Nikhil Kamath"]))
    ).all()
    assert found == [named.id]
    # the SQL form the retrieval filter will use
    count = db_session.execute(
        text("SELECT count(*) FROM transcript_chunks WHERE speakers @> ARRAY['Guest']")
    ).scalar_one()
    assert count == 1


def test_people_names_are_unique_and_voice_embedding_has_any_size(db_session):
    db_session.add(Person(name="Nikhil Kamath", voice_embedding=[0.1, 0.2, 0.3]))
    db_session.flush()
    db_session.add(Person(name="Other", voice_embedding=[0.1] * 256))
    db_session.flush()
    person = db_session.scalar(select(Person).where(Person.name == "Nikhil Kamath"))
    assert person.voice_samples == 0
    db_session.add(Person(name="Nikhil Kamath"))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_one_diarization_per_video(db_session):
    video = make_video(db_session, make_channel(db_session))
    db_session.add(Diarization(video_id=video.id, model="m", turns=[]))
    db_session.flush()
    db_session.add(Diarization(video_id=video.id, model="m", turns=[]))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_one_row_per_label_and_defaults_are_unknown(db_session):
    video = make_video(db_session, make_channel(db_session))
    row = VideoSpeaker(video_id=video.id, label="SPEAKER_00")
    db_session.add(row)
    db_session.flush()
    db_session.refresh(row)
    assert (row.attribution, row.speaking_seconds, row.person_id) == ("unknown", 0.0, None)
    db_session.add(VideoSpeaker(video_id=video.id, label="SPEAKER_00"))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_deleting_a_person_keeps_the_speaker_rows_unnamed(db_session):
    video = make_video(db_session, make_channel(db_session))
    person = Person(name="Guest")
    db_session.add(person)
    db_session.flush()
    row = VideoSpeaker(video_id=video.id, label="SPEAKER_00", person_id=person.id)
    db_session.add(row)
    db_session.flush()
    db_session.execute(delete(Person).where(Person.id == person.id))
    db_session.refresh(row)
    assert row.person_id is None


def test_deleting_a_video_removes_its_diarization_and_speakers(db_session):
    video = make_video(db_session, make_channel(db_session))
    db_session.add_all(
        [
            Diarization(video_id=video.id, model="m", turns=[]),
            VideoSpeaker(video_id=video.id, label="SPEAKER_00"),
        ]
    )
    db_session.flush()
    db_session.execute(delete(Video).where(Video.id == video.id))
    assert db_session.scalars(select(Diarization)).all() == []
    assert db_session.scalars(select(VideoSpeaker)).all() == []


def test_exchanges_default_to_qa_and_go_with_their_video(db_session):
    video = make_video(db_session, make_channel(db_session))
    row = ExchangeRow(
        video_id=video.id,
        start_seconds=0.0,
        end_seconds=60.0,
        question_start=0.0,
        question_end=5.0,
        asker="Host",
        answerers=["Guest", "SPEAKER_02"],
    )
    db_session.add(row)
    db_session.flush()
    db_session.refresh(row)
    assert (row.kind, row.answerers) == ("qa", ["Guest", "SPEAKER_02"])
    assert (row.source, row.confidence) == ("host", None)
    assert row.created_at is not None
    indexdef = db_session.execute(
        text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_exchanges_video_start'")
    ).scalar_one()
    assert "(video_id, start_seconds)" in indexdef
    db_session.execute(delete(Video).where(Video.id == video.id))
    assert db_session.scalars(select(ExchangeRow)).all() == []


def test_chunk_context_defaults_to_null_and_is_not_searched(db_session):
    video = make_video(db_session, make_channel(db_session))
    chunk = make_chunk(db_session, video, text="gold rally")
    db_session.refresh(chunk)
    assert chunk.context is None
    chunk.context = "Q (Host): nvidia?"
    db_session.flush()
    found = db_session.scalars(
        select(TranscriptChunk.id).where(
            TranscriptChunk.text_search.op("@@")(text("to_tsquery('simple', 'nvidia')"))
        )
    ).all()
    assert found == []


def test_llm_cache_is_keyed_by_model_and_prompt_hash(db_session):
    from raven.models import LLMCache

    db_session.add(LLMCache(model="m", prompt_hash="h" * 64, answer={"question": True}))
    db_session.flush()
    row = db_session.get(LLMCache, ("m", "h" * 64))
    assert row.answer == {"question": True} and row.created_at is not None
