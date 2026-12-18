"""Database orchestration for ingestion: channels -> videos -> transcripts -> chunks.

Each function does one stage and commits after every unit of work (a channel, a video), so a
crash or a YouTube block half-way keeps everything done so far. All the stages are idempotent:
running them twice never duplicates rows.

The outside world (YouTube Data API, transcript source, cleaner, chunker) is passed in, which
is what lets the tests use fakes.
"""

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from raven.ingest.chunking import Chunker
from raven.ingest.clean import clean_segments
from raven.ingest.types import Segment
from raven.models import Channel, Transcript, TranscriptChunk, Video
from raven.youtube.data_api import YouTubeDataClient
from raven.youtube.transcripts import (
    TranscriptBlocked,
    TranscriptSource,
    TranscriptUnavailable,
)

log = logging.getLogger(__name__)

CleanFn = Callable[[Sequence[Segment]], list[Segment]]


@dataclass
class DiscoverReport:
    new: int = 0
    existing: int = 0
    skipped_short: int = 0
    scanned: int = 0  # uploads looked at, Shorts included


@dataclass
class FetchReport:
    fetched: int = 0
    unavailable: int = 0
    failed: int = 0
    blocked: bool = False


@dataclass
class ChunkReport:
    videos: int = 0
    chunks: int = 0


def add_channel(session: Session, client: YouTubeDataClient, handle_or_id: str) -> Channel:
    """Resolve a handle/id on YouTube and insert the channel, or refresh it if known."""
    info = client.resolve_channel(handle_or_id)
    channel = session.scalar(
        select(Channel).where(Channel.youtube_channel_id == info.youtube_channel_id)
    )
    if channel is None:
        channel = Channel(youtube_channel_id=info.youtube_channel_id, name=info.name)
        session.add(channel)
    channel.name = info.name
    channel.uploads_playlist_id = info.uploads_playlist_id
    session.commit()
    return channel


def discover_videos(
    session: Session,
    client: YouTubeDataClient,
    channel: Channel,
    max_videos: int = 50,
    min_duration_seconds: int = 180,
    max_scan: int = 500,
) -> DiscoverReport:
    """Make sure we know the channel's `max_videos` newest LONG videos; insert new ones as pending.

    Uploads are read page by page (newest first). Videos shorter than `min_duration_seconds`
    (Shorts, teasers, upcoming livestreams that report a zero duration) are skipped and do not
    count towards `max_videos`, so a channel that posts mostly Shorts is still covered: we keep
    paging until we have enough long videos. Videos we already have count towards `max_videos`
    and are left untouched. `max_scan` caps how many uploads we look at in total, so a channel
    of nothing but Shorts cannot make us page forever (each page costs 1 quota unit).
    """
    report = DiscoverReport()
    if not channel.uploads_playlist_id:
        raise ValueError(f"channel {channel.name!r} has no uploads playlist; re-add it")

    long_videos = 0  # existing + new long videos seen so far
    for page in client.iter_upload_pages(channel.uploads_playlist_id):
        page = page[: max_scan - report.scanned]
        report.scanned += len(page)
        ids = [v.youtube_video_id for v in page]
        known = set(
            session.scalars(select(Video.youtube_video_id).where(Video.youtube_video_id.in_(ids)))
        )
        fresh = [i for i in ids if i not in known]
        durations = client.video_durations(fresh) if fresh else {}

        for video in page:
            if long_videos >= max_videos:
                break
            if video.youtube_video_id in known:
                report.existing += 1  # stored videos are long by construction
                long_videos += 1
                continue
            seconds = durations.get(video.youtube_video_id, 0)
            if seconds < min_duration_seconds:
                report.skipped_short += 1
                continue
            session.add(
                Video(
                    youtube_video_id=video.youtube_video_id,
                    channel_id=channel.id,
                    title=video.title,
                    description=video.description,
                    published_at=video.published_at,
                    duration_seconds=seconds,
                    transcript_status="pending",
                )
            )
            report.new += 1
            long_videos += 1

        if long_videos >= max_videos or report.scanned >= max_scan:
            break
    session.commit()
    return report


def fetch_transcripts(
    session: Session,
    source: TranscriptSource,
    limit: int | None = None,
    retry_failed: bool = False,
    sleep: Callable[[float], None] = time.sleep,
    delay_seconds: float = 1.0,
) -> FetchReport:
    """Fetch captions for pending videos, newest first, one commit per video.

    unavailable -> status 'unavailable' (final); any other error -> 'failed' (retry with
    retry_failed); TranscriptBlocked -> stop at once and leave the video 'pending', because
    every following request would be refused too.
    """
    statuses = ["pending", "failed"] if retry_failed else ["pending"]
    query = (
        select(Video)
        .where(Video.transcript_status.in_(statuses), Video.channel.has(Channel.enabled))
        .order_by(Video.published_at.desc(), Video.id)
    )
    if limit is not None:
        query = query.limit(limit)
    videos = list(session.scalars(query))
    report = FetchReport()
    for position, video in enumerate(videos):
        if position > 0 and delay_seconds > 0:
            sleep(delay_seconds)
        try:
            fetched = source.fetch(video.youtube_video_id)
        except TranscriptBlocked as exc:
            log.warning("blocked by YouTube on %s: %s", video.youtube_video_id, exc)
            report.blocked = True
            return report
        except TranscriptUnavailable as exc:
            log.info("no transcript for %s: %s", video.youtube_video_id, exc)
            video.transcript_status = "unavailable"
            report.unavailable += 1
        except Exception:
            log.exception("failed to fetch transcript for %s", video.youtube_video_id)
            video.transcript_status = "failed"
            report.failed += 1
        else:
            _store_transcript(session, video, fetched)
            report.fetched += 1
        session.commit()
    return report


def _store_transcript(session: Session, video: Video, fetched) -> None:
    segments = [
        {"text": s.text, "start": s.start, "duration": s.duration} for s in fetched.segments
    ]
    existing = session.scalar(
        select(Transcript).where(
            Transcript.video_id == video.id, Transcript.language == fetched.language
        )
    )
    if existing is None:
        session.add(
            Transcript(
                video_id=video.id,
                language=fetched.language,
                is_generated=fetched.is_generated,
                segments=segments,
            )
        )
    else:
        existing.is_generated = fetched.is_generated
        existing.segments = segments
    video.transcript_status = "fetched"


def chunk_videos(
    session: Session,
    chunker: Chunker,
    clean: CleanFn = clean_segments,
    rechunk: bool = False,
    video_ids: Sequence[int] | None = None,
) -> ChunkReport:
    """Chunk every video that has a transcript, one commit per video.

    Videos that already have chunks from THIS chunker are skipped unless `rechunk` is set, in
    which case only this chunker's rows are replaced. Other chunkers' rows are never touched.
    `video_ids` are database ids (videos.id), not YouTube ids.
    """
    query = select(Video).where(Video.id.in_(select(Transcript.video_id))).order_by(Video.id)
    if video_ids is not None:
        query = query.where(Video.id.in_(video_ids))
    report = ChunkReport()
    for video in list(session.scalars(query)):
        has_chunks = session.scalar(
            select(TranscriptChunk.id)
            .where(TranscriptChunk.video_id == video.id, TranscriptChunk.chunker == chunker.name)
            .limit(1)
        )
        if has_chunks and not rechunk:
            continue
        transcript = session.scalars(
            select(Transcript)
            .where(Transcript.video_id == video.id)
            .order_by(Transcript.fetched_at.desc(), Transcript.id.desc())
        ).first()
        assert transcript is not None
        raw = [
            Segment(s["text"], float(s["start"]), float(s["duration"])) for s in transcript.segments
        ]
        chunks = chunker.chunk(clean(raw))
        session.execute(
            delete(TranscriptChunk).where(
                TranscriptChunk.video_id == video.id, TranscriptChunk.chunker == chunker.name
            )
        )
        session.add_all(
            TranscriptChunk(
                video_id=video.id,
                chunker=chunker.name,
                chunk_index=c.index,
                text=c.text,
                start_seconds=c.start_seconds,
                end_seconds=c.end_seconds,
                token_count=c.token_count,
            )
            for c in chunks
        )
        session.commit()
        report.videos += 1
        report.chunks += len(chunks)
    return report
