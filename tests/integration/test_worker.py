"""The home worker with fake stages on a real Postgres: order, progress, reject / fail / blocked,
pause, a bad id, an interrupted job; and the real check stage with a fake YouTube client."""

from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text

from raven import jobs
from raven.models import Channel, IngestJob, Video, WorkerStatus
from raven.worker import Blocked, PipelineStages, Reject, Worker
from tests.factories import make_channel, make_video

pytestmark = pytest.mark.integration

A, B = "aaaaaaaaaaa", "bbbbbbbbbbb"


class FakeStages:
    def __init__(self, session, fail_at=None, error=None):
        self.session, self.fail_at, self.error = session, fail_at, error
        self.ran: list[tuple[str, str]] = []

    def run(self, stage, session, ctx, report):
        self.ran.append((stage, ctx["youtube_video_id"]))
        if stage == "check":
            video = make_video(session, make_channel(session))
            ctx["video_id"] = video.id
        if stage == "diarize":
            report(0.5, "halfway")
        if stage == self.fail_at:
            raise self.error


def worker(db, stages, **kw):
    @contextmanager
    def sessions():
        yield db

    clock = kw.pop("clock", None) or (lambda: 1000.0)
    return Worker(
        sessions, stages, "home", "0.1", heartbeat_s=None, clock=clock, sleep=lambda s: None
    )


def queue(db, vid=A, who="me" * 32):
    return jobs.submit(db, vid, who).job


def test_a_job_runs_every_stage_in_order_and_ends_done(db_session):
    job = queue(db_session)
    stages = FakeStages(db_session)
    assert worker(db_session, stages).run_once() == "done"
    assert [s for s, _ in stages.ran] == jobs.STAGE_NAMES
    assert {v for _, v in stages.ran} == {A}
    db_session.refresh(job)
    assert job.status == "done" and job.video_id is not None and job.finished_at
    assert set(job.stages) == set(jobs.STAGE_NAMES)
    assert all(isinstance(v["ms"], int) for v in job.stages.values())
    view = jobs.job_view(db_session, job)
    assert [s["state"] for s in view["steps"]] == ["done"] * len(jobs.STAGES)
    assert db_session.get(WorkerStatus, "home").current_job is None


def test_nothing_queued_is_idle_and_the_worker_shows_online(db_session):
    assert worker(db_session, FakeStages(db_session)).run_once() == "idle"
    assert db_session.get(WorkerStatus, "home").last_seen_at is not None


def test_a_rejected_video_stops_with_its_reason_and_doesnt_count(db_session):
    job = queue(db_session)
    stages = FakeStages(db_session, "captions", Reject("This video has no captions Raven can use."))
    assert worker(db_session, stages).run_once() == "rejected"
    db_session.refresh(job)
    assert job.status == "rejected" and "no captions" in job.message
    assert [s for s, _ in stages.ran] == ["check", "captions"]
    assert jobs.submit(db_session, B, "me" * 32).outcome == "queued"  # limit not used up


def test_a_failure_is_recorded_with_its_type_and_the_next_job_still_runs(db_session):
    first = queue(db_session)
    stages = FakeStages(db_session, "chunks", RuntimeError("no chunks were made"))
    w = worker(db_session, stages)
    assert w.run_once() == "failed"
    db_session.refresh(first)
    assert first.status == "failed" and first.error == "RuntimeError: no chunks were made"
    assert first.message == "Something went wrong on our side."
    queue(db_session, B, "ot" * 32)
    stages.fail_at = None
    assert w.run_once() == "done"


def test_a_youtube_block_fails_the_job_and_backs_off(db_session):
    queue(db_session)
    now = [1000.0]
    w = worker(db_session, FakeStages(db_session, "audio", Blocked("audio")), clock=lambda: now[0])
    assert w.run_once() == "failed"
    second = queue(db_session, B, "ot" * 32)
    assert w.run_once() == "blocked"
    db_session.refresh(second)
    assert second.status == "queued"  # left alone, not burned
    now[0] += 31 * 60
    w.stages = FakeStages(db_session)
    assert w.run_once() == "done"


def test_paused_takes_nothing(db_session):
    job = queue(db_session)
    jobs.set_paused(db_session, "home", True)
    stages = FakeStages(db_session)
    assert worker(db_session, stages).run_once() == "paused"
    assert stages.ran == [] and job.status == "queued"


def test_a_bad_id_never_reaches_a_stage(db_session):
    db_session.execute(text("alter table ingest_jobs drop constraint ck_ingest_jobs_video_id"))
    db_session.add(IngestJob(id="evil", youtube_video_id="$(id)>x", stages={}))
    db_session.flush()
    stages = FakeStages(db_session)
    assert worker(db_session, stages).run_once() == "idle"
    assert stages.ran == [] and db_session.get(IngestJob, "evil").status == "failed"


def test_a_job_taken_back_midway_stops(db_session):
    job = queue(db_session)

    class TakeBack(FakeStages):
        def run(self, stage, session, ctx, report):
            super().run(stage, session, ctx, report)
            if stage == "audio":
                session.execute(
                    text("update ingest_jobs set status = 'queued' where id = :id"), {"id": job.id}
                )

    stages = TakeBack(db_session)
    assert worker(db_session, stages).run_once() == "dropped"
    assert [s for s, _ in stages.ran] == ["check", "captions", "audio"]


def test_progress_reaches_the_job_row(db_session):
    job = queue(db_session)
    seen = []

    class Watch(FakeStages):
        def run(self, stage, session, ctx, report):
            super().run(stage, session, ctx, report)
            if stage == "diarize":
                row = session.get(IngestJob, job.id)
                seen.append((row.stage, row.stage_progress, row.message))

    worker(db_session, Watch(db_session)).run_once()
    assert seen == [("diarize", 0.5, "halfway")]


def test_loop_once_runs_everything_queued_then_returns(db_session):
    queue(db_session)
    queue(db_session, B, "ot" * 32)
    stages = FakeStages(db_session)
    worker(db_session, stages).loop(once=True)
    assert [v for s, v in stages.ran if s == "check"] == [A, B]


def test_a_job_left_running_by_this_worker_is_queued_again_at_start(db_session):
    job = queue(db_session)
    jobs.claim(db_session, "home")
    stages = FakeStages(db_session)
    worker(db_session, stages).loop(once=True)
    db_session.refresh(job)
    assert job.status == "done" and job.attempts == 2


# ---------------------------------------------------------------------- the real check stage


def details(**over):
    base = dict(
        youtube_video_id=A,
        youtube_channel_id="UCnew",
        channel_title="New Channel",
        title="A long conversation",
        description="",
        published_at=datetime(2026, 12, 1, tzinfo=UTC),
        duration_seconds=50 * 60,
        privacy="public",
        live="none",
        audio_language="en",
    )
    return SimpleNamespace(**{**base, **over})


class FakeYouTube:
    def __init__(self, d):
        self.d = d
        self.resolved = []

    def video_details(self, vid):
        return self.d

    def resolve_channel(self, cid):
        self.resolved.append(cid)
        return SimpleNamespace(
            youtube_channel_id=cid, name="New Channel", uploads_playlist_id="UUnew"
        )


@pytest.mark.parametrize(
    ("over", "reason"),
    [
        ({"privacy": "private"}, "private"),
        ({"live": "upcoming"}, "Live streams"),
        ({"duration_seconds": 271 * 60}, "4 h 31 min long; Raven takes videos up to 4.5 hours"),
        ({"duration_seconds": 60}, "too short"),
        ({"audio_language": "hi"}, "English"),
    ],
)
def test_check_rejects_what_raven_cant_take(db_session, over, reason):
    stages = PipelineStages(FakeYouTube(details(**over)))
    with pytest.raises(Reject, match=reason):
        stages.check(db_session, {"youtube_video_id": A}, lambda *a: None)
    assert db_session.scalar(select(Video).where(Video.youtube_video_id == A)) is None


def test_check_rejects_a_missing_video(db_session):
    with pytest.raises(Reject, match="doesn't exist"):
        PipelineStages(FakeYouTube(None)).check(db_session, {"youtube_video_id": A}, print)


def test_a_four_hour_episode_is_accepted(db_session):
    ctx = {"youtube_video_id": A}
    PipelineStages(FakeYouTube(details(duration_seconds=4 * 3600 + 29 * 60))).check(
        db_session, ctx, lambda *a: None
    )
    assert ctx["video_id"]


def test_check_adds_the_video_and_its_channel_without_following_the_channel(db_session):
    yt = FakeYouTube(details())
    ctx = {"youtube_video_id": A}
    PipelineStages(yt).check(db_session, ctx, lambda *a: None)
    video = db_session.get(Video, ctx["video_id"])
    assert video.youtube_video_id == A and video.transcript_status == "pending"
    assert video.duration_seconds == 3000
    channel = db_session.scalar(select(Channel).where(Channel.youtube_channel_id == "UCnew"))
    assert channel.enabled is False and yt.resolved == ["UCnew"]
    # a second run (job resumed) reuses both
    PipelineStages(yt).check(db_session, ctx, lambda *a: None)
    assert yt.resolved == ["UCnew"]


def test_check_refuses_a_bad_id_itself(db_session):
    with pytest.raises(jobs.UnsafeJob):
        PipelineStages(FakeYouTube(details())).check(
            db_session, {"youtube_video_id": "../x"}, print
        )


def test_the_stage_map_is_exactly_the_job_stages():
    stages = PipelineStages(FakeYouTube(None))
    assert list(stages._steps) == jobs.STAGE_NAMES
