"""Tiny helpers to create rows in tests without repeating boilerplate."""

from datetime import UTC, datetime
from itertools import count

from sqlalchemy.orm import Session

from raven.models import Channel, TranscriptChunk, Video

_seq = count(1)


def make_channel(session: Session, name: str = "Creator A") -> Channel:
    n = next(_seq)
    channel = Channel(youtube_channel_id=f"UC_test_{n}", name=name)
    session.add(channel)
    session.flush()
    return channel


def make_video(
    session: Session,
    channel: Channel,
    title: str = "NVIDIA outlook",
    published_at: datetime | None = None,
) -> Video:
    n = next(_seq)
    video = Video(
        youtube_video_id=f"vid_{n}",
        channel_id=channel.id,
        title=title,
        published_at=published_at or datetime(2026, 12, 7, tzinfo=UTC),
    )
    session.add(video)
    session.flush()
    return video


def make_chunk(
    session: Session,
    video: Video,
    text: str = "nvidia ka valuation abhi bahut high hai",
    chunk_index: int = 0,
    start: float = 0.0,
    end: float = 30.0,
    chunker: str = "test_v1",
    embedding: list[float] | None = None,
) -> TranscriptChunk:
    chunk = TranscriptChunk(
        video_id=video.id,
        chunker=chunker,
        chunk_index=chunk_index,
        text=text,
        start_seconds=start,
        end_seconds=end,
        embedding=embedding,
    )
    session.add(chunk)
    session.flush()
    return chunk
