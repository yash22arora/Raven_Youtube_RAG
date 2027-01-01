"""ORM models. The Alembic migrations are the source of truth for the schema;
keep these in sync with them.

Tables
------
channels           the creators you follow
videos             one row per upload, discovered from the channel's uploads playlist
transcripts        the RAW caption segments exactly as fetched (JSONB). Kept so you can
                   re-chunk with a new strategy without hitting YouTube again.
transcript_chunks  chunks produced by a named chunker. Several chunkers can coexist
                   (column `chunker`), which is how the Phase 1 comparison works.
people             named speakers, with a voice profile (embedding) for matching across episodes
diarizations       one per video: the speaker turns pyannote found (JSONB)
video_speakers     one per (video, label): who a label is (person + attribution state), its voice
                   embedding and speaking time
exchanges          question + answer spans by time (who asked, who answered), derived from turns
chunk_claims       Phase 4: claim-level stance extraction (bullish/bearish/...)
query_logs         every question, what was retrieved and what was answered (debugging + evals)
embedding_cache    every text ever embedded, keyed by (model, sha256 of the text), so re-chunking
                   and re-running experiments never pays OpenAI twice for the same text
episode_briefs     one per video: a cited summary and suggested questions (raven.briefs)
traces             one per answered question: plan, tool calls, validation, cost (raven.traces)
ingest_jobs        videos added from the UI, run by the home worker; stage and progress (raven.jobs)
worker_status      when each home worker last polled, what it runs, paused or not
"""

from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import text as sql_text  # `text` is a column name inside TranscriptChunk
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from raven.config import EMBEDDING_DIM

TRANSCRIPT_STATUSES = ("pending", "fetched", "unavailable", "failed")
STANCES = ("bullish", "bearish", "neutral", "conditional", "uncertain")


class Base(DeclarativeBase):
    pass


class Channel(Base):
    __tablename__ = "channels"

    id: Mapped[int] = mapped_column(primary_key=True)
    youtube_channel_id: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(Text)
    uploads_playlist_id: Mapped[str | None] = mapped_column(String(64))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    videos: Mapped[list["Video"]] = relationship(back_populates="channel")


class Video(Base):
    __tablename__ = "videos"
    __table_args__ = (
        CheckConstraint(
            "transcript_status IN ('pending', 'fetched', 'unavailable', 'failed')",
            name="ck_videos_transcript_status",
        ),
        Index("ix_videos_channel_published", "channel_id", "published_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    youtube_video_id: Mapped[str] = mapped_column(String(32), unique=True)
    channel_id: Mapped[int] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    transcript_status: Mapped[str] = mapped_column(String(16), server_default="pending")
    # [{"start": 0.0, "end": 60.0, "title": "Intro"}, ...] parsed from the description.
    # NULL = not parsed yet; [] = parsed, no valid chapter list.
    chapters: Mapped[list[dict] | None] = mapped_column(JSONB)
    # Where the chapters came from: 'description', 'youtube' (yt-dlp), 'none' (YouTube was asked
    # and has none) or NULL (YouTube not asked yet).
    chapters_source: Mapped[str | None] = mapped_column(String(16))
    # People the title / description / chapters name (the speaker check's choices); null = not
    # worked out yet (raven.speakers.pipeline.suggest_voices)
    people_mentioned: Mapped[list[str] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    channel: Mapped[Channel] = relationship(back_populates="videos")


class Transcript(Base):
    __tablename__ = "transcripts"
    __table_args__ = (UniqueConstraint("video_id", "language", name="uq_transcripts_video_lang"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"))
    language: Mapped[str] = mapped_column(String(16))  # e.g. "en", "hi", "en-IN"
    is_generated: Mapped[bool] = mapped_column(Boolean)  # YouTube auto-captions vs uploaded
    source: Mapped[str] = mapped_column(String(32), server_default="youtube_captions")
    # [{"text": "...", "start": 12.3, "duration": 2.1}, ...] exactly as fetched
    segments: Mapped[list[dict]] = mapped_column(JSONB)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TranscriptChunk(Base):
    __tablename__ = "transcript_chunks"
    __table_args__ = (
        UniqueConstraint("video_id", "chunker", "chunk_index", name="uq_chunks_video_chunker_idx"),
        CheckConstraint("end_seconds >= start_seconds", name="ck_chunks_time_order"),
        CheckConstraint("start_seconds >= 0", name="ck_chunks_start_nonneg"),
        Index("ix_chunks_text_search", "text_search", postgresql_using="gin"),
        Index("ix_transcript_chunks_topics", "topics", postgresql_using="gin"),
        Index("ix_transcript_chunks_speakers", "speakers", postgresql_using="gin"),
        Index(
            "ix_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"))
    chunker: Mapped[str] = mapped_column(String(64))  # strategy + version, e.g. "time_window_v1"
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    # Embedded together with `text` but never shown or quoted (turns_v1); NULL otherwise.
    context: Mapped[str | None] = mapped_column(Text)
    start_seconds: Mapped[float] = mapped_column(Float)
    end_seconds: Mapped[float] = mapped_column(Float)
    token_count: Mapped[int | None] = mapped_column(Integer)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    # Titles of the YouTube chapters this chunk overlaps, most-overlapped first ([] = none).
    topics: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=sql_text("'{}'"))
    # Names of the people speaking in this chunk, most speaking time first ([] = unknown or no
    # diarization). Only labels with a name and attribution != 'unknown' are listed.
    speakers: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=sql_text("'{}'"))
    # 'simple' config = lowercase + split, no English stemming. Chosen because the corpus is
    # English + Hinglish: English stemming would mangle romanised Hindi words.
    text_search: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('simple', text)", persisted=True)
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Person(Base):
    __tablename__ = "people"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    # Voice profile; no fixed size because it depends on the diarization model.
    voice_embedding: Mapped[list[float] | None] = mapped_column(Vector())
    voice_samples: Mapped[int] = mapped_column(Integer, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Diarization(Base):
    __tablename__ = "diarizations"

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), unique=True)
    model: Mapped[str] = mapped_column(String(128))
    # [{"start": 0.0, "end": 12.4, "label": "SPEAKER_00"}, ...] (Turn.to_dict())
    turns: Mapped[list[dict]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class VideoSpeaker(Base):
    __tablename__ = "video_speakers"
    __table_args__ = (UniqueConstraint("video_id", "label", name="uq_video_speakers_video_label"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"))
    label: Mapped[str] = mapped_column(String(32))  # SPEAKER_00 ...
    person_id: Mapped[int | None] = mapped_column(ForeignKey("people.id", ondelete="SET NULL"))
    # verified / probable / unknown; an 'unknown' voice is never shown with a name.
    attribution: Mapped[str] = mapped_column(String(16), server_default="unknown")
    method: Mapped[str | None] = mapped_column(String(16))  # manual / llm / voice
    confidence: Mapped[float | None] = mapped_column(Float)
    embedding: Mapped[list[float] | None] = mapped_column(Vector())
    speaking_seconds: Mapped[float] = mapped_column(Float, server_default="0")
    # 2g: host / co-host / guest / role_voice / none (non-speech) / unknown, how sure, and the
    # signal that decided it (registry / handoffs / name / not_host / non_speech).
    role: Mapped[str | None] = mapped_column(String(16))
    role_confidence: Mapped[float | None] = mapped_column(Float)
    role_signal: Mapped[str | None] = mapped_column(String(16))
    # For a voice still unknown: who it probably is and why. Only ever shown to the admin in the
    # speaker check (never applied, never in answers); cleared once the voice is named.
    suggested_name: Mapped[str | None] = mapped_column(String(200))
    suggestion_reason: Mapped[str | None] = mapped_column(Text)
    # how sure the guess is (0-1); a strong guess is also applied as `probable` (auto_probable)
    suggestion_confidence: Mapped[float | None] = mapped_column(Float)

    person: Mapped[Person | None] = relationship()


class ChannelHost(Base):
    """2g registry: who hosts a channel (filled once per channel by a human). Matched to a
    video's voices by name, so it works wherever voice matching or naming found the person."""

    __tablename__ = "channel_hosts"

    channel_id: Mapped[int] = mapped_column(
        ForeignKey("channels.id", ondelete="CASCADE"), primary_key=True
    )
    person_id: Mapped[int] = mapped_column(
        ForeignKey("people.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(String(16), server_default="host")  # host / co-host
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    person: Mapped[Person] = relationship()


class ExchangeRow(Base):
    """A question and its answer (raven.speakers.exchanges.Exchange), keyed by time."""

    __tablename__ = "exchanges"
    __table_args__ = (Index("ix_exchanges_video_start", "video_id", "start_seconds"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"))
    start_seconds: Mapped[float] = mapped_column(Float)
    end_seconds: Mapped[float] = mapped_column(Float)
    question_start: Mapped[float] = mapped_column(Float)
    question_end: Mapped[float] = mapped_column(Float)
    # Person names, or the raw label (SPEAKER_03) for a voice that is not named.
    asker: Mapped[str] = mapped_column(Text)
    answerers: Mapped[list[str]] = mapped_column(ARRAY(Text))
    kind: Mapped[str] = mapped_column(String(16), server_default="qa")
    # How the question was decided: "host" (2e host rules), "rules" or "llm" (2f labelers)
    source: Mapped[str] = mapped_column(String(16), server_default="host")
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChunkClaim(Base):
    __tablename__ = "chunk_claims"
    __table_args__ = (
        CheckConstraint(
            "stance IN ('bullish', 'bearish', 'neutral', 'conditional', 'uncertain')",
            name="ck_claims_stance",
        ),
        Index("ix_claims_entity_stance", "entity", "stance"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    chunk_id: Mapped[int] = mapped_column(ForeignKey("transcript_chunks.id", ondelete="CASCADE"))
    entity: Mapped[str] = mapped_column(Text)
    ticker: Mapped[str | None] = mapped_column(String(16))
    stance: Mapped[str] = mapped_column(String(16))
    topic: Mapped[str | None] = mapped_column(Text)
    claim: Mapped[str] = mapped_column(Text)
    evidence_type: Mapped[str | None] = mapped_column(String(32))  # opinion / fact / prediction
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class QueryLog(Base):
    __tablename__ = "query_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    question: Mapped[str] = mapped_column(Text)
    parsed_query: Mapped[dict | None] = mapped_column(JSONB)
    retrieved: Mapped[list | None] = mapped_column(JSONB)  # chunk ids + scores per stage
    answer: Mapped[str | None] = mapped_column(Text)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LLMCache(Base):
    """Every LLM answer paid for (raven.llm.DBCachedJSON), keyed by model + prompt hash."""

    __tablename__ = "llm_cache"

    model: Mapped[str] = mapped_column(String(64), primary_key=True)
    prompt_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    answer: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EmbeddingCache(Base):
    __tablename__ = "embedding_cache"

    model: Mapped[str] = mapped_column(String(64), primary_key=True)
    text_hash: Mapped[str] = mapped_column(String(64), primary_key=True)  # sha256 hex of the text
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EpisodeBrief(Base):
    """A video's cited summary and suggested questions, built once at ingestion (raven.briefs).

    `points`: [{"text", "citations": [api Citation dicts]}], every citation checked by the
    citation validator. `questions`: [{"question", "start", "end"}], each one answered once by
    the agent while building (so tapping it is a cache hit and never abstains).
    `inputs_hash` covers what the brief was built from (lines + names + prompt version): a
    brief whose inputs changed (renamed speakers, re-chunking) is stale and rebuilt.
    """

    __tablename__ = "episode_briefs"

    video_id: Mapped[int] = mapped_column(
        ForeignKey("videos.id", ondelete="CASCADE"), primary_key=True
    )
    headline: Mapped[str | None] = mapped_column(Text)
    points: Mapped[list[dict]] = mapped_column(JSONB)
    questions: Mapped[list[dict]] = mapped_column(JSONB)
    prompt_version: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64))
    inputs_hash: Mapped[str] = mapped_column(String(64))
    stats: Mapped[dict] = mapped_column(JSONB, server_default=sql_text("'{}'"))
    cost_usd: Mapped[float] = mapped_column(Float, server_default=sql_text("0"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Trace(Base):
    """One answered question, for debugging, cost accounting and rate limits (raven.traces).

    `detail` holds the run: the plan, each step with its timing (searches with their hits, the
    evidence read, the draft, validation verdicts, the repair), citations and issues.
    `client_hash` is a salted hash of the caller's IP (never the IP itself); NULL for the CLI.
    """

    __tablename__ = "traces"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # = AskResponse.answer_id
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    source: Mapped[str] = mapped_column(String(16))  # api | cli | bench | brief
    client_hash: Mapped[str | None] = mapped_column(String(64))
    question: Mapped[str] = mapped_column(Text)
    video_ids: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    speaker: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))  # answered | abstained | error
    validation_status: Mapped[str | None] = mapped_column(String(16))
    model: Mapped[str | None] = mapped_column(String(64))
    prompt_version: Mapped[str | None] = mapped_column(String(32))
    input_tokens: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
    output_tokens: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
    cost_usd: Mapped[float] = mapped_column(Float, server_default=sql_text("0"))
    latency_ms: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
    detail: Mapped[dict] = mapped_column(JSONB, server_default=sql_text("'{}'"))
    error: Mapped[str | None] = mapped_column(Text)


class IngestJob(Base):
    """A video someone asked to add from the UI (MVP launch L5). The hosted API inserts it; the
    worker on the home machine claims it, runs the pipeline stage by stage and records progress
    here, which the UI streams. The only input the worker acts on is `youtube_video_id`, an
    11-character id checked by the API, by this table and again by the worker (raven.jobs).

    `stages` maps a stage name to {"ms": duration} once it is done. At most one queued or running
    job per video (partial unique index)."""

    __tablename__ = "ingest_jobs"
    __table_args__ = (
        CheckConstraint(
            "status in ('queued', 'running', 'done', 'failed', 'rejected')",
            name="ck_ingest_jobs_status",
        ),
        CheckConstraint("youtube_video_id ~ '^[A-Za-z0-9_-]{11}$'", name="ck_ingest_jobs_video_id"),
        Index("ix_ingest_jobs_status_created", "status", "created_at"),
        Index("ix_ingest_jobs_client_created", "client_hash", "created_at"),
        Index(
            "ux_ingest_jobs_active_video",
            "youtube_video_id",
            unique=True,
            postgresql_where=sql_text("status in ('queued', 'running')"),
        ),
    )

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    youtube_video_id: Mapped[str] = mapped_column(String(11))
    client_hash: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), server_default="queued")
    stage: Mapped[str | None] = mapped_column(String(16))
    stage_progress: Mapped[float | None] = mapped_column(Float)
    message: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
    stages: Mapped[dict] = mapped_column(JSONB, server_default=sql_text("'{}'"))
    video_id: Mapped[int | None] = mapped_column(ForeignKey("videos.id", ondelete="SET NULL"))
    worker: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WorkerStatus(Base):
    """One row per home worker: when it last polled (so the UI can say online / offline), what it
    is running, and whether it is paused (`raven worker --pause`)."""

    __tablename__ = "worker_status"

    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    version: Mapped[str | None] = mapped_column(String(32))
    current_job: Mapped[str | None] = mapped_column(String(16))
    paused: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("false"))
