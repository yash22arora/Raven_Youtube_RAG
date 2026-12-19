"""YouTube's chapters as a fallback: fetch_youtube_chapters, assign_chapters and fetch_transcripts.

The source is a fake. With a 300 s video the canned YouTube chapters are A 0-100, B 100-200 and
C 200-300; the description below has none, DESCRIPTION in test_chapters_pipeline has Intro,
NVIDIA and Gold.
"""

from contextlib import contextmanager

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from raven import cli
from raven.ingest.chapters import Chapter
from raven.ingest.pipeline import assign_chapters, fetch_transcripts, fetch_youtube_chapters
from raven.models import Transcript, Video
from raven.youtube.chapters import ChapterFetchError
from raven.youtube.transcripts import TranscriptBlocked
from tests.factories import make_channel, make_chunk, make_video
from tests.integration.test_chapters_pipeline import DESCRIPTION, seed_video, topics_by_index
from tests.integration.test_pipeline import FakeSource as FakeTranscripts
from tests.integration.test_pipeline import ok

pytestmark = pytest.mark.integration

YT = [Chapter(0, 100, "A"), Chapter(100, 200, "B"), Chapter(200, 300, "C")]
YT_DICTS = [c.to_dict() for c in YT]


class FakeChapters:
    """Scripted per video id: a chapter list, or an exception to raise."""

    def __init__(self, script: dict[str, list[Chapter] | Exception] | None = None, default=None):
        self.script = script or {}
        self.default = YT if default is None else default
        self.calls: list[tuple[str, float]] = []

    def fetch(self, video_id: str, duration_seconds: float) -> list[Chapter]:
        self.calls.append((video_id, duration_seconds))
        outcome = self.script.get(video_id, self.default)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def plain_video(session: Session, youtube_id: str, channel=None) -> Video:
    video = seed_video(session, description="no list here")
    video.youtube_video_id = youtube_id
    session.flush()
    return video


def test_description_beats_youtube(db_session: Session) -> None:
    video = seed_video(db_session)  # the description has a chapter list
    source = FakeChapters()

    report = fetch_youtube_chapters(db_session, source, sleep=lambda s: None)

    assert (report.checked, report.found, report.none, report.failed) == (0, 0, 0, 0)
    assert source.calls == []
    assert video.chapters_source is None


def test_found_chapters_are_stored_and_tag_chunks(db_session: Session) -> None:
    video = plain_video(db_session, "a")
    make_chunk(db_session, video, start=0.0, end=30.0, chunk_index=0)
    make_chunk(db_session, video, start=150.0, end=250.0, chunk_index=1)
    source = FakeChapters()

    report = fetch_youtube_chapters(db_session, source, sleep=lambda s: None)
    assert (report.checked, report.found, report.none, report.failed, report.blocked) == (
        1,
        1,
        0,
        0,
        False,
    )
    assert source.calls == [("a", 300)]
    assert video.chapters == YT_DICTS
    assert video.chapters_source == "youtube"

    assigned = assign_chapters(db_session)
    assert (assigned.videos, assigned.with_chapters, assigned.chunks_tagged) == (1, 1, 2)
    assert video.chapters == YT_DICTS  # kept, not overwritten with []
    assert video.chapters_source == "youtube"
    # 150-250 overlaps B 50 s and C 50 s: a tie goes to the earlier chapter
    assert topics_by_index(db_session, video, "test_v1") == [["A"], ["B", "C"]]


def test_youtube_without_chapters_marks_none(db_session: Session) -> None:
    video = plain_video(db_session, "a")
    source = FakeChapters(default=[])

    report = fetch_youtube_chapters(db_session, source, sleep=lambda s: None)
    assert (report.checked, report.found, report.none) == (1, 0, 1)
    assert video.chapters == []
    assert video.chapters_source == "none"

    again = fetch_youtube_chapters(db_session, source, sleep=lambda s: None)
    assert again.checked == 0
    assert len(source.calls) == 1  # 'none' is final


def test_failure_leaves_null_and_is_retried(db_session: Session) -> None:
    video = plain_video(db_session, "a")
    broken = FakeChapters({"a": ChapterFetchError("video unavailable")})

    report = fetch_youtube_chapters(db_session, broken, sleep=lambda s: None)
    assert (report.checked, report.failed, report.blocked) == (1, 1, False)
    assert video.chapters is None
    assert video.chapters_source is None

    report = fetch_youtube_chapters(db_session, FakeChapters(), sleep=lambda s: None)
    assert (report.checked, report.found, report.failed) == (1, 1, 0)
    assert video.chapters_source == "youtube"


def test_unexpected_exception_is_a_failure_not_a_crash(db_session: Session) -> None:
    video = plain_video(db_session, "a")
    source = FakeChapters({"a": RuntimeError("boom")})

    report = fetch_youtube_chapters(db_session, source, sleep=lambda s: None)

    assert (report.failed, report.blocked) == (1, False)
    assert video.chapters_source is None


def test_blocked_stops_the_run_and_later_videos_stay_null(db_session: Session) -> None:
    a, b, c = (plain_video(db_session, i) for i in "abc")
    source = FakeChapters({"b": TranscriptBlocked("not a bot")})

    report = fetch_youtube_chapters(db_session, source, sleep=lambda s: None)

    assert report.blocked is True
    assert report.found == 1
    assert [call[0] for call in source.calls] == ["a", "b"]  # never tried c
    assert (a.chapters_source, b.chapters_source, c.chapters_source) == ("youtube", None, None)


def test_videos_already_answered_are_not_fetched_again(db_session: Session) -> None:
    done = plain_video(db_session, "a")
    done.chapters, done.chapters_source = YT_DICTS, "youtube"
    none = plain_video(db_session, "b")
    none.chapters, none.chapters_source = [], "none"
    no_duration = plain_video(db_session, "c")
    no_duration.duration_seconds = None
    db_session.flush()
    source = FakeChapters()

    report = fetch_youtube_chapters(db_session, source, sleep=lambda s: None)

    assert report.checked == 0
    assert source.calls == []


def test_delay_between_requests_but_not_before_the_first(db_session: Session) -> None:
    plain_video(db_session, "a")
    seed_video(db_session)  # has description chapters: skipped, so it costs no delay
    plain_video(db_session, "c")
    plain_video(db_session, "d")
    sleeps: list[float] = []

    report = fetch_youtube_chapters(
        db_session, FakeChapters(), sleep=sleeps.append, delay_seconds=0.5
    )

    assert report.checked == 3
    assert sleeps == [0.5, 0.5]


def test_video_ids_filter(db_session: Session) -> None:
    wanted = plain_video(db_session, "a")
    other = plain_video(db_session, "b")
    source = FakeChapters()

    fetch_youtube_chapters(db_session, source, sleep=lambda s: None, video_ids=[wanted.id])

    assert [c[0] for c in source.calls] == ["a"]
    assert other.chapters_source is None


def test_assign_keeps_youtube_chapters_but_description_wins(db_session: Session) -> None:
    video = plain_video(db_session, "a")
    video.chapters, video.chapters_source = YT_DICTS, "youtube"
    make_chunk(db_session, video, start=0.0, end=30.0)
    db_session.flush()

    assign_chapters(db_session)
    assert video.chapters == YT_DICTS
    assert topics_by_index(db_session, video, "test_v1") == [["A"]]

    video.description = DESCRIPTION  # the creator adds a list later
    db_session.flush()
    assign_chapters(db_session)
    assert video.chapters_source == "description"
    assert [c["title"] for c in video.chapters] == ["Intro", "NVIDIA", "Gold"]
    assert topics_by_index(db_session, video, "test_v1") == [["Intro"]]


def test_assign_leaves_unasked_videos_unasked(db_session: Session) -> None:
    video = plain_video(db_session, "a")
    none = plain_video(db_session, "b")
    none.chapters_source = "none"
    db_session.flush()

    assign_chapters(db_session)

    assert (video.chapters, video.chapters_source) == ([], None)  # still to be asked
    assert (none.chapters, none.chapters_source) == ([], "none")


def test_removed_description_list_makes_the_video_askable_again(db_session: Session) -> None:
    video = plain_video(db_session, "a")
    video.description = DESCRIPTION
    db_session.flush()
    assign_chapters(db_session)
    assert video.chapters_source == "description"

    video.description = "no list any more"
    db_session.flush()
    assign_chapters(db_session)
    assert (video.chapters, video.chapters_source) == ([], None)  # YouTube gets asked next run


# ---------------------------------------------------------------- fetch_transcripts


def seed_pending(session: Session, ids: list[str], description: str = "no list here") -> None:
    channel = make_channel(session)
    for i, vid in enumerate(ids):
        video = make_video(session, channel)
        video.youtube_video_id = vid
        video.description = description
        video.duration_seconds = 300
        video.published_at = video.published_at.replace(day=20 - i)  # newest first
    session.flush()


def test_fetch_transcripts_also_fetches_chapters(db_session: Session) -> None:
    seed_pending(db_session, ["a", "b"])
    chapters = FakeChapters({"b": []})

    report = fetch_transcripts(
        db_session,
        FakeTranscripts({"a": ok(), "b": ok()}),
        sleep=lambda s: None,
        chapter_source=chapters,
    )

    assert report.fetched == 2
    by_id = {v.youtube_video_id: v for v in db_session.scalars(select(Video))}
    assert by_id["a"].chapters_source == "youtube"
    assert by_id["a"].chapters == YT_DICTS
    assert by_id["b"].chapters_source == "none"
    assert len(db_session.scalars(select(Transcript)).all()) == 2


def test_fetch_transcripts_skips_chapters_when_the_description_has_them(
    db_session: Session,
) -> None:
    seed_pending(db_session, ["a"], description=DESCRIPTION)
    chapters = FakeChapters()

    fetch_transcripts(
        db_session, FakeTranscripts({"a": ok()}), sleep=lambda s: None, chapter_source=chapters
    )

    assert chapters.calls == []


def test_fetch_transcripts_without_chapter_source_does_not_touch_chapters(
    db_session: Session,
) -> None:
    seed_pending(db_session, ["a"])

    fetch_transcripts(db_session, FakeTranscripts({"a": ok()}), sleep=lambda s: None)

    assert db_session.scalars(select(Video)).one().chapters_source is None


def test_chapter_error_never_fails_the_transcript(db_session: Session) -> None:
    seed_pending(db_session, ["a"])
    chapters = FakeChapters({"a": ChapterFetchError("nope")})

    report = fetch_transcripts(
        db_session, FakeTranscripts({"a": ok()}), sleep=lambda s: None, chapter_source=chapters
    )

    video = db_session.scalars(select(Video)).one()
    assert (report.fetched, report.failed, report.blocked) == (1, 0, False)
    assert video.transcript_status == "fetched"
    assert video.chapters_source is None  # retried by `ingest chapters --fetch-missing`


def test_blocked_chapter_fetch_keeps_the_transcript_and_stops(db_session: Session) -> None:
    seed_pending(db_session, ["a", "b"])
    chapters = FakeChapters({"a": TranscriptBlocked("429")})
    transcripts = FakeTranscripts({"a": ok(), "b": ok()})

    report = fetch_transcripts(
        db_session, transcripts, sleep=lambda s: None, chapter_source=chapters
    )

    statuses = {v.youtube_video_id: v.transcript_status for v in db_session.scalars(select(Video))}
    assert report.blocked is True
    assert report.fetched == 1
    assert statuses == {"a": "fetched", "b": "pending"}
    assert transcripts.calls == ["a"]
    assert len(db_session.scalars(select(Transcript)).all()) == 1


# ---------------------------------------------------------------- CLI


def run_cli(db_session: Session, monkeypatch, source, *args):
    @contextmanager
    def fake_session():
        yield db_session

    monkeypatch.setattr(cli, "open_session", fake_session)
    monkeypatch.setattr(cli, "YtDlpChapterSource", lambda: source)
    return CliRunner().invoke(cli.app, ["ingest", "chapters", *args])


def test_cli_fetch_missing_reports_and_shows_the_source(db_session: Session, monkeypatch) -> None:
    video = plain_video(db_session, "a")
    video.title = "Auto chapters"
    make_chunk(db_session, video, start=0.0, end=30.0)
    db_session.flush()

    result = run_cli(db_session, monkeypatch, FakeChapters(), "--fetch-missing", "--show")

    assert result.exit_code == 0, result.output
    assert "youtube: checked=1 found=1 none=0 failed=0\n" in result.output
    assert "Auto chapters  [youtube]\n  00:00  A\n  01:40  B\n  03:20  C\n" in result.output
    assert result.output.strip().endswith(
        "videos=1 with_chapters=1 chunks_tagged=1 (description=0 youtube=1)"
    )


def test_cli_blocked_still_assigns_and_exits_2(db_session: Session, monkeypatch) -> None:
    plain_video(db_session, "a")
    plain_video(db_session, "b")
    source = FakeChapters({"b": TranscriptBlocked("not a bot")})

    result = run_cli(db_session, monkeypatch, source, "--fetch-missing", "--delay", "0")

    assert result.exit_code == 2
    assert "youtube: checked=1 found=1 none=0 failed=0" in result.output
    assert "videos=2 with_chapters=1 chunks_tagged=0 (description=0 youtube=1)" in result.output
