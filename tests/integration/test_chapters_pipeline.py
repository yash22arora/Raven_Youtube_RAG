"""assign_chapters and chunk_videos' topics against real Postgres.

The expected values follow the rules in src/raven/ingest/chapters.py: with the description
below and a 300 s video the chapters are Intro 0-60, NVIDIA 60-120 and Gold 120-300.
"""

from contextlib import contextmanager

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from raven import cli
from raven.ingest.pipeline import assign_chapters, chunk_videos
from raven.models import Transcript, TranscriptChunk, Video
from tests.factories import make_channel, make_chunk, make_video
from tests.integration.test_pipeline import RAW, PairChunker

pytestmark = pytest.mark.integration

DESCRIPTION = "Timestamps\n0:00 Intro\n1:00 NVIDIA\n2:00 Gold\n\nFollow me on X"
CHAPTERS = [
    {"start": 0.0, "end": 60.0, "title": "Intro"},
    {"start": 60.0, "end": 120.0, "title": "NVIDIA"},
    {"start": 120.0, "end": 300.0, "title": "Gold"},
]


def seed_video(
    session: Session, description: str | None = DESCRIPTION, duration: int | None = 300
) -> Video:
    video = make_video(session, make_channel(session))
    video.description = description
    video.duration_seconds = duration
    session.flush()
    return video


def topics_by_index(session: Session, video: Video, chunker: str) -> list[list[str]]:
    return [
        c.topics
        for c in session.scalars(
            select(TranscriptChunk)
            .where(TranscriptChunk.video_id == video.id, TranscriptChunk.chunker == chunker)
            .order_by(TranscriptChunk.chunk_index)
        )
    ]


def seed_spans(session: Session, video: Video) -> None:
    # Two chunkers over the same video: the topics must be set whatever made the chunk.
    for chunker, spans in {
        "a_v1": [(0.0, 30.0), (50.0, 130.0)],
        "b_v1": [(130.0, 200.0), (200.0, 300.0)],
    }.items():
        for i, (start, end) in enumerate(spans):
            make_chunk(session, video, chunk_index=i, start=start, end=end, chunker=chunker)


def test_assign_stores_chapters_and_tags_chunks_of_every_chunker(db_session: Session) -> None:
    video = seed_video(db_session)
    seed_spans(db_session, video)

    report = assign_chapters(db_session)

    assert (report.videos, report.with_chapters, report.chunks_tagged) == (1, 1, 4)
    assert video.chapters == CHAPTERS
    assert video.chapters_source == "description"
    # 50-130 overlaps NVIDIA 60 s, Intro 10 s, Gold 10 s: most overlapped first, ties earlier.
    assert topics_by_index(db_session, video, "a_v1") == [["Intro"], ["NVIDIA", "Intro", "Gold"]]
    assert topics_by_index(db_session, video, "b_v1") == [["Gold"], ["Gold"]]


def test_video_without_a_chapter_list_gets_empty_chapters_and_topics(db_session: Session) -> None:
    video = seed_video(db_session, description="Just a description, 3:00 is when it gets good")
    make_chunk(db_session, video, start=0.0, end=30.0)

    report = assign_chapters(db_session)

    assert (report.videos, report.with_chapters, report.chunks_tagged) == (1, 0, 0)
    assert video.chapters == []  # parsed, nothing valid (not NULL)
    assert topics_by_index(db_session, video, "test_v1") == [[]]


def test_assign_is_idempotent(db_session: Session) -> None:
    video = seed_video(db_session)
    seed_spans(db_session, video)
    first = assign_chapters(db_session)
    topics = topics_by_index(db_session, video, "a_v1")

    second = assign_chapters(db_session)

    assert second == first
    assert video.chapters == CHAPTERS
    assert topics_by_index(db_session, video, "a_v1") == topics


def test_changed_description_replaces_chapters_and_topics(db_session: Session) -> None:
    video = seed_video(db_session)
    seed_spans(db_session, video)
    assign_chapters(db_session)

    video.description = "0:00 Start\n1:00 Silver\n2:00 Oil"
    db_session.flush()
    assign_chapters(db_session)

    assert [c["title"] for c in video.chapters] == ["Start", "Silver", "Oil"]
    assert topics_by_index(db_session, video, "a_v1") == [["Start"], ["Silver", "Start", "Oil"]]

    video.description = "no chapters any more"
    db_session.flush()
    assign_chapters(db_session)
    assert video.chapters == []
    assert topics_by_index(db_session, video, "a_v1") == [[], []]


def test_video_without_duration_is_skipped(db_session: Session) -> None:
    video = seed_video(db_session, duration=None)
    make_chunk(db_session, video)

    report = assign_chapters(db_session)

    assert (report.videos, report.with_chapters, report.chunks_tagged) == (0, 0, 0)
    assert video.chapters is None  # still "not parsed yet"
    assert topics_by_index(db_session, video, "test_v1") == [[]]


def test_chunk_videos_tags_new_chunks_when_chapters_are_already_stored(
    db_session: Session,
) -> None:
    video = seed_video(db_session)
    video.chapters = CHAPTERS
    db_session.add(Transcript(video_id=video.id, language="en", is_generated=True, segments=RAW))
    db_session.flush()

    chunk_videos(db_session, PairChunker(), clean=list)

    # Chunks are 0-4 s and 5-6.5 s, both inside Intro.
    assert topics_by_index(db_session, video, "pairs_v1") == [["Intro"], ["Intro"]]


def test_chunk_videos_leaves_topics_empty_when_chapters_are_not_parsed(
    db_session: Session,
) -> None:
    video = seed_video(db_session)  # chapters stays NULL
    db_session.add(Transcript(video_id=video.id, language="en", is_generated=True, segments=RAW))
    db_session.flush()

    chunk_videos(db_session, PairChunker(), clean=list)

    assert video.chapters is None
    assert topics_by_index(db_session, video, "pairs_v1") == [[], []]


def test_video_ids_filter_only_touches_those_videos(db_session: Session) -> None:
    wanted = seed_video(db_session)
    other = seed_video(db_session)
    make_chunk(db_session, wanted, start=0.0, end=30.0)
    make_chunk(db_session, other, start=0.0, end=30.0)

    report = assign_chapters(db_session, video_ids=[wanted.id])

    assert report.videos == 1
    assert wanted.chapters == CHAPTERS
    assert other.chapters is None
    assert topics_by_index(db_session, wanted, "test_v1") == [["Intro"]]
    assert topics_by_index(db_session, other, "test_v1") == [[]]


def test_cli_chapters_prints_chapters_and_summary(db_session: Session, monkeypatch) -> None:
    with_list = seed_video(db_session)
    with_list.title = "Gold and NVIDIA"
    make_chunk(db_session, with_list, start=0.0, end=30.0)
    without = seed_video(db_session, description="no list here")
    without.title = "Plain video"

    @contextmanager
    def fake_session():
        yield db_session

    monkeypatch.setattr(cli, "open_session", fake_session)
    result = CliRunner().invoke(
        cli.app, ["ingest", "chapters", "--show", "--video", with_list.youtube_video_id]
    )

    assert result.exit_code == 0, result.output
    assert (
        "Gold and NVIDIA  [description]\n  00:00  Intro\n  01:00  NVIDIA\n  02:00  Gold\n"
        in result.output
    )
    assert "Plain video" not in result.output  # --video limits the run
    assert result.output.strip().endswith(
        "videos=1 with_chapters=1 chunks_tagged=1 (description=1 youtube=0)"
    )
