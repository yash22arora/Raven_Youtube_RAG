"""The job queue on a real Postgres: submit with limits, claim, stages, reclaim, the UI view."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DataError, IntegrityError

from raven import jobs
from raven.config import get_settings
from raven.models import IngestJob
from tests.factories import make_channel, make_chunk, make_video

pytestmark = pytest.mark.integration

A, B, C = "aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"
ME, OTHER = "me" * 32, "ot" * 32


def submit(db, vid, who=ME):
    return jobs.submit(db, f"https://youtu.be/{vid}", who)


def test_a_new_video_is_queued_once_and_a_second_submit_joins_it(db_session):
    first = submit(db_session, A)
    assert first.outcome == "queued" and first.job.status == "queued"
    again = submit(db_session, A, OTHER)
    assert again.outcome == "existing_job" and again.job.id == first.job.id


def test_an_ingested_video_returns_its_page_without_a_job_or_a_count(db_session):
    video = make_video(db_session, make_channel(db_session))
    video.youtube_video_id = A
    make_chunk(db_session, video)
    r = submit(db_session, A)
    assert r.outcome == "existing_video" and r.job is None
    assert submit(db_session, B).outcome == "queued"  # the limit wasn't used up


def test_one_new_video_per_ip_per_day(db_session):
    assert submit(db_session, A).outcome == "queued"
    r = submit(db_session, B)
    assert r.outcome == "limited" and "1 new video a day" in r.message
    assert r.retry_at is not None and r.retry_at > datetime.now(UTC)
    assert submit(db_session, B, OTHER).outcome == "queued"


def test_rejected_and_failed_jobs_dont_count(db_session):
    job = submit(db_session, A).job
    jobs.reject(db_session, job, "Longer than 4.5 hours.")
    second = submit(db_session, B).job
    jobs.fail(db_session, second, "boom")
    assert submit(db_session, C).outcome == "queued"


def test_a_global_daily_cap_stops_everyone(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "new_videos_per_day", 2)
    assert submit(db_session, A, "x" * 64).outcome == "queued"
    assert submit(db_session, B, "y" * 64).outcome == "queued"
    r = submit(db_session, C, "z" * 64)
    assert r.outcome == "limited" and "all the videos it can today" in r.message


def test_the_day_resets_at_midnight_ist():
    late = datetime(2027, 1, 1, 18, 29, tzinfo=UTC)  # 23:59 IST
    assert jobs.day_start(late) == datetime(2027, 1, 1, 0, 0, tzinfo=UTC) + timedelta(
        hours=-5, minutes=-30
    )
    assert jobs.next_reset(late).astimezone(UTC) == datetime(2027, 1, 1, 18, 30, tzinfo=UTC)


def test_the_database_refuses_a_bad_video_id_whatever_writes_it(db_session):
    for bad in ("../../etc/x", "aaaaaaaaaaa\n", "short"):
        with pytest.raises((IntegrityError, DataError)), db_session.begin_nested():
            db_session.add(IngestJob(id=f"bad{len(bad)}", youtube_video_id=bad, stages={}))
            db_session.flush()


def test_claim_takes_the_oldest_and_never_the_same_job_twice(db_session):
    a = submit(db_session, A).job
    b = submit(db_session, B, OTHER).job
    db_session.execute(
        text("update ingest_jobs set created_at = now() - interval '1 minute' where id = :id"),
        {"id": a.id},
    )
    first = jobs.claim(db_session, "home")
    second = jobs.claim(db_session, "home")
    assert (first.id, second.id) == (a.id, b.id)
    assert first.status == "running" and first.attempts == 1 and first.worker == "home"
    assert jobs.claim(db_session, "home") is None


def test_a_bad_id_that_slipped_in_is_failed_not_run(db_session):
    db_session.execute(text("alter table ingest_jobs drop constraint ck_ingest_jobs_video_id"))
    db_session.add(IngestJob(id="evil", youtube_video_id="$(rm -rf ~)", stages={}))
    db_session.flush()
    assert jobs.claim(db_session, "home") is None
    evil = db_session.get(IngestJob, "evil")
    assert evil.status == "failed" and "refusing" in evil.error


def test_stages_record_their_time_and_the_view_shows_the_stepper(db_session):
    job = submit(db_session, A).job
    view = jobs.job_view(db_session, job)
    assert view["status"] == "queued" and view["queue_position"] == 1
    assert [s["state"] for s in view["steps"]] == ["pending"] * len(jobs.STAGES)
    assert view["worker_online"] is False

    jobs.touch_worker(db_session, "home", "0.1", None)
    jobs.claim(db_session, "home")
    jobs.start_stage(db_session, job, "check")
    jobs.start_stage(db_session, job, "captions")
    jobs.progress(db_session, job, 0.4, "fetching")
    view = jobs.job_view(db_session, job)
    states = {s["name"]: s["state"] for s in view["steps"]}
    assert states["check"] == "done" and states["captions"] == "running"
    assert states["audio"] == "pending" and view["stage_progress"] == 0.4
    assert view["worker_online"] is True and view["queue_position"] is None
    assert isinstance(next(s["ms"] for s in view["steps"] if s["name"] == "check"), int)
    running = next(s for s in view["steps"] if s["name"] == "captions")
    assert running["started_at"] and view["started_at"]
    assert all(s["started_at"] is None for s in view["steps"] if s["state"] != "running")

    video = make_video(db_session, make_channel(db_session))
    jobs.finish(db_session, job, video.id)
    view = jobs.job_view(db_session, job)
    assert view["status"] == "done" and view["video_id"] == video.youtube_video_id
    assert {s["state"] for s in view["steps"]} <= {"done", "skipped"}


def test_an_unknown_stage_is_refused(db_session):
    job = submit(db_session, A).job
    with pytest.raises(ValueError):
        jobs.start_stage(db_session, job, "rm -rf")


def test_an_interrupted_job_is_queued_again_once_then_failed(db_session):
    job = submit(db_session, A).job
    jobs.claim(db_session, "home")
    later = datetime.now(UTC) + timedelta(minutes=11)
    assert jobs.reclaim_stale(db_session, later) == 1
    assert job.status == "queued" and "Interrupted" in job.message
    assert not jobs.still_wanted(db_session, job.id)
    jobs.claim(db_session, "home")
    assert job.attempts == 2
    jobs.reclaim_stale(db_session, later + timedelta(minutes=11))
    assert job.status == "failed" and "interrupted" in job.error


def test_a_rejected_job_shows_where_it_stopped(db_session):
    job = submit(db_session, A).job
    jobs.claim(db_session, "home")
    jobs.start_stage(db_session, job, "check")
    jobs.reject(db_session, job, "Longer than 4.5 hours.")
    view = jobs.job_view(db_session, job)
    assert view["status"] == "rejected" and view["message"] == "Longer than 4.5 hours."
    assert view["steps"][0]["state"] == "done"  # the check ran; it said no


def test_pause_is_stored_on_the_worker_row(db_session):
    jobs.set_paused(db_session, "home", True)
    assert jobs.touch_worker(db_session, "home", "0.1", None).paused is True


def test_cli_adds_lists_and_shows_jobs(db_session, monkeypatch):
    from contextlib import contextmanager

    from typer.testing import CliRunner

    from raven import cli

    @contextmanager
    def fake_session():
        yield db_session

    monkeypatch.setattr(cli, "open_session", fake_session)
    runner = CliRunner()
    out = runner.invoke(cli.app, ["jobs", "add", "https://youtu.be/aaaaaaaaaaa"])
    assert out.exit_code == 0 and "aaaaaaaaaaa: queued" in out.stdout
    assert runner.invoke(cli.app, ["jobs", "add", "https://vimeo.com/1"]).exit_code == 2
    listed = runner.invoke(cli.app, ["jobs", "list"])
    assert "aaaaaaaaaaa queued" in listed.stdout
    job_id = listed.stdout.split()[0]
    shown = runner.invoke(cli.app, ["jobs", "show", job_id])
    assert shown.exit_code == 0 and '"queue_position": 1' in shown.stdout
