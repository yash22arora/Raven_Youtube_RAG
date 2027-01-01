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

from raven.ingest.chapters import Chapter, parse_chapters, topics_for_span
from raven.ingest.chunking import Chunker
from raven.ingest.chunking.turns import TurnsChunker
from raven.ingest.clean import clean_segments
from raven.ingest.types import Segment
from raven.models import Channel, ExchangeRow, Transcript, TranscriptChunk, Video
from raven.speakers.pipeline import (
    named_turns,
    speaker_names_for_span,
    video_host,
    video_speaker_context,
)
from raven.speakers.turns import label_segments
from raven.youtube.chapters import ChapterFetchError, ChapterSource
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
class YouTubeChapterReport:
    checked: int = 0  # videos we asked YouTube about
    found: int = 0
    none: int = 0  # YouTube has no chapters for it either
    failed: int = 0  # left NULL, retried next run
    blocked: bool = False


@dataclass
class ChunkReport:
    videos: int = 0
    chunks: int = 0


@dataclass
class ChapterReport:
    videos: int = 0
    with_chapters: int = 0
    chunks_tagged: int = 0  # chunks that got at least one topic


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
    chapter_source: ChapterSource | None = None,
    video_ids: Sequence[int] | None = None,
) -> FetchReport:
    """Fetch captions for pending videos, newest first, one commit per video.

    `video_ids` (database ids) limits the run to those videos, whether or not their channel is
    enabled: the worker fetches one submitted video without following its channel.

    unavailable -> status 'unavailable' (final); any other error -> 'failed' (retry with
    retry_failed); TranscriptBlocked -> stop at once and leave the video 'pending', because
    every following request would be refused too.

    With `chapter_source`, a video whose transcript was stored and whose description has no
    chapters also gets YouTube's chapters. A block there keeps the transcript and stops the run;
    any other chapter error never fails the transcript.
    """
    statuses = ["pending", "failed"] if retry_failed else ["pending"]
    query = (
        select(Video)
        .where(Video.transcript_status.in_(statuses))
        .order_by(Video.published_at.desc(), Video.id)
    )
    if video_ids is not None:
        query = query.where(Video.id.in_(video_ids))
    else:
        query = query.where(Video.channel.has(Channel.enabled))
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
            if chapter_source is not None and _needs_youtube_chapters(video):
                session.commit()  # the transcript is safe whatever happens to the chapters
                if delay_seconds > 0:
                    sleep(delay_seconds)  # two requests per video: keep them apart too
                try:
                    _fetch_youtube_chapters(video, chapter_source, YouTubeChapterReport())
                except TranscriptBlocked as exc:
                    log.warning("blocked by YouTube on %s: %s", video.youtube_video_id, exc)
                    report.blocked = True
                    return report
        session.commit()
    return report


def _needs_youtube_chapters(video: Video) -> bool:
    """Has a duration, YouTube not asked yet, and no chapter list in the description."""
    return (
        video.duration_seconds is not None
        and video.chapters_source is None
        and not parse_chapters(video.description, video.duration_seconds)
    )


def _fetch_youtube_chapters(
    video: Video, source: ChapterSource, report: YouTubeChapterReport
) -> None:
    """Ask `source` for one video and store the answer on the row (the caller commits).

    Raises TranscriptBlocked; every other error is logged and counted, and the video stays NULL.
    """
    assert video.duration_seconds is not None
    report.checked += 1
    try:
        chapters = source.fetch(video.youtube_video_id, video.duration_seconds)
    except TranscriptBlocked:
        report.checked -= 1  # the request was refused, not answered
        raise
    except ChapterFetchError as exc:
        log.warning("no chapter answer for %s: %s", video.youtube_video_id, exc)
        report.failed += 1
    except Exception:
        log.exception("failed to fetch YouTube chapters for %s", video.youtube_video_id)
        report.failed += 1
    else:
        video.chapters = [c.to_dict() for c in chapters]
        video.chapters_source = "youtube" if chapters else "none"
        if chapters:
            report.found += 1
        else:
            report.none += 1


def fetch_youtube_chapters(
    session: Session,
    source: ChapterSource,
    sleep: Callable[[float], None] = time.sleep,
    delay_seconds: float = 1.0,
    video_ids: Sequence[int] | None = None,
) -> YouTubeChapterReport:
    """Ask YouTube (through `source`) for chapters of videos whose description has none.

    Only videos with a duration, `chapters_source` NULL and no chapter list in the description
    are asked, so a video answered once ('youtube' or 'none') is never asked again. A failure
    leaves the video NULL to be retried; TranscriptBlocked stops the run. One commit per video.
    `video_ids` are database ids (videos.id), not YouTube ids.
    """
    query = select(Video).where(Video.chapters_source.is_(None)).order_by(Video.id)
    if video_ids is not None:
        query = query.where(Video.id.in_(video_ids))
    report = YouTubeChapterReport()
    requests = 0
    for video in list(session.scalars(query)):
        if not _needs_youtube_chapters(video):
            continue
        if requests > 0 and delay_seconds > 0:
            sleep(delay_seconds)
        requests += 1
        try:
            _fetch_youtube_chapters(video, source, report)
        except TranscriptBlocked as exc:
            log.warning("blocked by YouTube on %s: %s", video.youtube_video_id, exc)
            report.blocked = True
            return report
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
    turns_questions: str = "stored",
) -> ChunkReport:
    """Chunk every video that has a transcript, one commit per video.

    Videos that already have chunks from THIS chunker are skipped unless `rechunk` is set, in
    which case only this chunker's rows are replaced. Other chunkers' rows are never touched.
    `video_ids` are database ids (videos.id), not YouTube ids.

    A TurnsChunker also gets one speaker per caption segment when the video is diarized; without
    a diarization it falls back to its plain pause rules. Its questions come from the stored
    exchanges (T3', `turns_questions="stored"`) or, for experiments, the host rule (T3, "host").
    """
    if turns_questions not in ("stored", "host"):
        raise ValueError(f"turns_questions must be stored or host, not {turns_questions!r}")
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
        segments = clean(raw)
        turns = named_turns(session, video) if isinstance(chunker, TurnsChunker) else None
        if turns is None:
            chunks = chunker.chunk(segments)
        else:
            stored = session.execute(
                select(ExchangeRow.question_start, ExchangeRow.question_end, ExchangeRow.asker)
                .where(ExchangeRow.video_id == video.id)
                .order_by(ExchangeRow.question_start)
            ).all()
            chunks = chunker.chunk_with_speakers(
                segments,
                label_segments(segments, turns),
                host=video_host(session, video, turns),
                # T3': the stored exchanges say who asked what; without any, the host rule
                questions=([tuple(row) for row in stored] or None)
                if turns_questions == "stored"
                else None,
            )
        speaker_context = video_speaker_context(session, video.id)  # None: not diarized
        chapters = [Chapter.from_dict(d) for d in video.chapters] if video.chapters else []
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
                context=c.context,
                start_seconds=c.start_seconds,
                end_seconds=c.end_seconds,
                token_count=c.token_count,
                topics=topics_for_span(chapters, c.start_seconds, c.end_seconds)
                if chapters
                else [],
                speakers=speaker_names_for_span(
                    speaker_context[0], speaker_context[1], c.start_seconds, c.end_seconds
                )
                if speaker_context
                else [],
            )
            for c in chunks
        )
        session.commit()
        report.videos += 1
        report.chunks += len(chunks)
    return report


def assign_chapters(session: Session, video_ids: Sequence[int] | None = None) -> ChapterReport:
    """Set each video's chapters and tag all of its chunks, one commit per video.

    Priority: chapters in the description ('description'); else, if YouTube's chapters were
    fetched earlier ('youtube'), those are kept; else none. Works on every chunker's chunks, so
    run it after chunking or before: `chunk_videos` also tags new chunks from the stored
    chapters. Videos without a duration are skipped (their `chapters` stays NULL, because the
    last chapter needs the duration to end). Re-running replaces the old chapters and topics, so
    a changed description is picked up.
    `video_ids` are database ids (videos.id), not YouTube ids.
    """
    query = select(Video).order_by(Video.id)
    if video_ids is not None:
        query = query.where(Video.id.in_(video_ids))
    report = ChapterReport()
    for video in list(session.scalars(query)):
        if video.duration_seconds is None:
            continue
        chapters = parse_chapters(video.description, video.duration_seconds)
        if chapters:
            video.chapters = [c.to_dict() for c in chapters]
            video.chapters_source = "description"
        elif video.chapters_source == "youtube":
            chapters = [Chapter.from_dict(d) for d in video.chapters or []]
        else:
            video.chapters = []
            if video.chapters_source == "description":
                video.chapters_source = None  # the list was removed: ask YouTube next time
        for chunk in session.scalars(
            select(TranscriptChunk).where(TranscriptChunk.video_id == video.id)
        ):
            chunk.topics = topics_for_span(chapters, chunk.start_seconds, chunk.end_seconds)
            report.chunks_tagged += bool(chunk.topics)
        session.commit()
        report.videos += 1
        report.with_chapters += bool(chapters)
    return report
