"""Ingestion pipeline against real Postgres, with fake YouTube client / transcript source."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from raven.ingest.pipeline import add_channel, chunk_videos, discover_videos, fetch_transcripts
from raven.ingest.types import Chunk, Segment, build_chunks
from raven.models import Transcript, TranscriptChunk, Video
from raven.youtube.data_api import ChannelInfo, VideoInfo
from raven.youtube.transcripts import (
    FetchedTranscript,
    TranscriptBlocked,
    TranscriptUnavailable,
)
from tests.factories import make_channel, make_chunk, make_video

pytestmark = pytest.mark.integration


class FakeClient:
    def __init__(self, name: str = "Creator", channel_id: str = "UCfake1") -> None:
        self.info = ChannelInfo(channel_id, name, "UUfake1")
        self.uploads: list[VideoInfo] = []
        self.durations: dict[str, int] = {}

    def resolve_channel(self, handle_or_id: str) -> ChannelInfo:
        return self.info

    def list_uploads(self, playlist_id: str, max_videos: int = 50, published_after=None):
        return self.uploads[:max_videos]

    page_size = 50
    pages_requested = 0

    def iter_upload_pages(self, playlist_id: str, published_after=None):
        for i in range(0, len(self.uploads), self.page_size):
            self.pages_requested += 1
            yield self.uploads[i : i + self.page_size]

    def video_durations(self, ids: list[str]) -> dict[str, int]:
        return {i: self.durations[i] for i in ids if i in self.durations}


def upload(video_id: str, days_ago: int = 0) -> VideoInfo:
    when = datetime(2026, 12, 1, tzinfo=UTC) - timedelta(days=days_ago)
    return VideoInfo(video_id, f"title {video_id}", "desc", when)


def test_add_channel_is_an_upsert(db_session: Session) -> None:
    client = FakeClient(name="Old Name")
    first = add_channel(db_session, client, "@x")
    client.info = ChannelInfo("UCfake1", "New Name", "UUnew")
    second = add_channel(db_session, client, "@x")
    assert first.id == second.id
    assert second.name == "New Name"
    assert second.uploads_playlist_id == "UUnew"


def test_discover_inserts_new_and_skips_shorts_and_is_idempotent(db_session: Session) -> None:
    client = FakeClient()
    channel = add_channel(db_session, client, "@x")
    client.uploads = [upload("long1", 0), upload("short1", 1), upload("long2", 2)]
    client.durations = {"long1": 600, "short1": 45, "long2": 180}

    report = discover_videos(db_session, client, channel)
    assert (report.new, report.existing, report.skipped_short) == (2, 0, 1)
    rows = {v.youtube_video_id: v for v in db_session.scalars(select(Video))}
    assert set(rows) == {"long1", "long2"}  # exactly 180 s is kept
    assert rows["long1"].duration_seconds == 600
    assert rows["long1"].transcript_status == "pending"
    assert rows["long1"].published_at == datetime(2026, 12, 1, tzinfo=UTC)

    again = discover_videos(db_session, client, channel)
    assert (again.new, again.existing) == (0, 2)
    assert len(list(db_session.scalars(select(Video)))) == 2


def test_discover_pages_past_shorts_until_it_finds_enough_long_videos(db_session: Session) -> None:
    # A channel whose 12 newest uploads are Shorts: looking at only the newest N uploads would
    # find nothing. Discovery keeps paging until it has `max_videos` long videos.
    client = FakeClient()
    client.page_size = 5
    channel = add_channel(db_session, client, "@x")
    shorts = [upload(f"short{i}", i) for i in range(12)]
    longs = [upload(f"long{i}", 20 + i) for i in range(3)]
    client.uploads = shorts + longs
    client.durations = {v.youtube_video_id: 45 for v in shorts} | {
        v.youtube_video_id: 900 for v in longs
    }

    report = discover_videos(db_session, client, channel, max_videos=2)
    assert (report.new, report.skipped_short) == (2, 12)
    stored = {v.youtube_video_id for v in db_session.scalars(select(Video))}
    assert stored == {"long0", "long1"}  # the two newest long videos, not the third


def test_discover_gives_up_after_max_scan_uploads(db_session: Session) -> None:
    client = FakeClient()
    client.page_size = 10
    channel = add_channel(db_session, client, "@x")
    client.uploads = [upload(f"short{i}", i) for i in range(30)]
    client.durations = {v.youtube_video_id: 30 for v in client.uploads}

    report = discover_videos(db_session, client, channel, max_videos=5, max_scan=20)
    assert (report.new, report.skipped_short, report.scanned) == (0, 20, 20)
    assert client.pages_requested == 2  # never asked for the third page


class FakeSource:
    """Scripted per video id: a FetchedTranscript, or an exception to raise."""

    def __init__(self, script: dict[str, FetchedTranscript | Exception]) -> None:
        self.script = script
        self.calls: list[str] = []

    def fetch(self, video_id: str) -> FetchedTranscript:
        self.calls.append(video_id)
        outcome = self.script[video_id]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def ok(text: str = "hello") -> FetchedTranscript:
    return FetchedTranscript("en", True, [Segment(text, 1.5, 2.0), Segment("world", 3.5, 1.0)])


def seed_videos(session: Session, ids_newest_first: list[str]) -> None:
    channel = make_channel(session)
    for days_ago, vid in enumerate(ids_newest_first):
        video = make_video(
            session,
            channel,
            published_at=datetime(2026, 12, 1, tzinfo=UTC) - timedelta(days=days_ago),
        )
        video.youtube_video_id = vid
    session.flush()


def status_of(session: Session) -> dict[str, str]:
    return {v.youtube_video_id: v.transcript_status for v in session.scalars(select(Video))}


def test_fetch_stores_raw_segments_and_statuses(db_session: Session) -> None:
    seed_videos(db_session, ["a", "b", "c"])
    source = FakeSource(
        {"a": ok(), "b": TranscriptUnavailable("disabled"), "c": RuntimeError("parse error")}
    )
    sleeps: list[float] = []
    report = fetch_transcripts(db_session, source, sleep=sleeps.append, delay_seconds=0.5)

    assert (report.fetched, report.unavailable, report.failed, report.blocked) == (1, 1, 1, False)
    assert status_of(db_session) == {"a": "fetched", "b": "unavailable", "c": "failed"}
    assert source.calls == ["a", "b", "c"]  # newest first
    assert sleeps == [0.5, 0.5]  # between videos, not before the first
    transcript = db_session.scalars(select(Transcript)).one()
    assert transcript.language == "en"
    assert transcript.is_generated is True
    assert transcript.segments == [
        {"text": "hello", "start": 1.5, "duration": 2.0},
        {"text": "world", "start": 3.5, "duration": 1.0},
    ]


def test_blocked_stops_run_and_keeps_rest_pending(db_session: Session) -> None:
    seed_videos(db_session, ["a", "b", "c"])
    source = FakeSource({"a": ok(), "b": TranscriptBlocked("ip"), "c": ok()})
    report = fetch_transcripts(db_session, source, sleep=lambda s: None)

    assert report.blocked is True
    assert report.fetched == 1
    assert source.calls == ["a", "b"]  # never tried c
    assert status_of(db_session) == {"a": "fetched", "b": "pending", "c": "pending"}


def test_limit_and_retry_failed(db_session: Session) -> None:
    seed_videos(db_session, ["a", "b", "c"])
    source = FakeSource({"a": RuntimeError("x"), "b": ok(), "c": ok()})
    fetch_transcripts(db_session, source, limit=2, sleep=lambda s: None)
    assert status_of(db_session) == {"a": "failed", "b": "fetched", "c": "pending"}

    source.script["a"] = ok()
    fetch_transcripts(db_session, source, sleep=lambda s: None)  # failed is not retried by default
    assert status_of(db_session)["a"] == "failed"
    fetch_transcripts(db_session, source, retry_failed=True, sleep=lambda s: None)
    assert status_of(db_session) == {"a": "fetched", "b": "fetched", "c": "fetched"}


class PairChunker:
    """Groups segments two at a time."""

    def __init__(self, name: str = "pairs_v1") -> None:
        self.name = name

    def groups(self, segments) -> list[tuple[int, int]]:
        return [(i, min(i + 1, len(segments) - 1)) for i in range(0, len(segments), 2)]

    def chunk(self, segments) -> list[Chunk]:
        return build_chunks(segments, self.groups(segments))


def seed_transcript(session: Session, segments: list[dict]) -> Video:
    video = make_video(session, make_channel(session))
    session.add(Transcript(video_id=video.id, language="en", is_generated=True, segments=segments))
    session.flush()
    return video


RAW = [
    {"text": "one", "start": 0.0, "duration": 2.0},
    {"text": "two", "start": 2.0, "duration": 2.0},
    {"text": "three", "start": 5.0, "duration": 1.5},
]


def chunks_of(session: Session, video: Video, chunker: str) -> list[TranscriptChunk]:
    return list(
        session.scalars(
            select(TranscriptChunk)
            .where(TranscriptChunk.video_id == video.id, TranscriptChunk.chunker == chunker)
            .order_by(TranscriptChunk.chunk_index)
        )
    )


def test_chunk_videos_writes_chunks_with_exact_timestamps(db_session: Session) -> None:
    video = seed_transcript(db_session, RAW)
    report = chunk_videos(db_session, PairChunker(), clean=list)
    assert (report.videos, report.chunks) == (1, 2)
    first, second = chunks_of(db_session, video, "pairs_v1")
    assert (first.chunk_index, first.text, first.start_seconds, first.end_seconds) == (
        0,
        "one two",
        0.0,
        4.0,
    )
    assert (second.chunk_index, second.text, second.start_seconds, second.end_seconds) == (
        1,
        "three",
        5.0,
        6.5,
    )
    assert first.token_count == 2
    assert first.embedding is None


def test_chunk_videos_skips_done_and_rechunk_replaces_only_own_rows(db_session: Session) -> None:
    video = seed_transcript(db_session, RAW)
    other = make_chunk(db_session, video, chunker="other_v1", text="keep me")
    chunk_videos(db_session, PairChunker(), clean=list)
    ids_before = [c.id for c in chunks_of(db_session, video, "pairs_v1")]

    skipped = chunk_videos(db_session, PairChunker(), clean=list)
    assert skipped.videos == 0
    assert [c.id for c in chunks_of(db_session, video, "pairs_v1")] == ids_before

    redone = chunk_videos(db_session, PairChunker(), clean=list, rechunk=True)
    assert (redone.videos, redone.chunks) == (1, 2)
    after = chunks_of(db_session, video, "pairs_v1")
    assert len(after) == 2
    assert not {c.id for c in after} & set(ids_before)
    assert [c.text for c in chunks_of(db_session, video, "other_v1")] == [other.text]


def test_chunk_videos_ignores_videos_without_transcript_and_filters_ids(
    db_session: Session,
) -> None:
    with_transcript = seed_transcript(db_session, RAW)
    other = seed_transcript(db_session, RAW)
    make_video(db_session, make_channel(db_session))  # no transcript
    report = chunk_videos(db_session, PairChunker(), clean=list, video_ids=[other.id])
    assert report.videos == 1
    assert chunks_of(db_session, with_transcript, "pairs_v1") == []
    assert len(chunks_of(db_session, other, "pairs_v1")) == 2


def test_chunk_videos_applies_clean(db_session: Session) -> None:
    video = seed_transcript(db_session, RAW)
    chunk_videos(db_session, PairChunker(), clean=lambda segs: [s for s in segs if s.text != "two"])
    assert [c.text for c in chunks_of(db_session, video, "pairs_v1")] == ["one three"]


def test_video_ids_fetch_only_those_even_on_a_channel_not_followed(db_session: Session) -> None:
    seed_videos(db_session, ["a", "b"])
    channel = db_session.scalars(select(Video)).first().channel
    channel.enabled = False  # a channel added by the worker for one submitted video
    b = db_session.scalar(select(Video).where(Video.youtube_video_id == "b"))
    source = FakeSource({"b": ok()})
    report = fetch_transcripts(db_session, source, video_ids=[b.id], delay_seconds=0)
    assert report.fetched == 1 and source.calls == ["b"]
    assert fetch_transcripts(db_session, FakeSource({}), delay_seconds=0).fetched == 0
