"""The add-a-video API: submit, limits, reading a job, the progress stream."""

import json
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from raven import jobs
from raven.api import main
from raven.api.main import app, get_job_sessions
from raven.db import get_session
from raven.traces import hash_client
from tests.factories import make_channel, make_chunk, make_video

pytestmark = pytest.mark.integration

A, B = "aaaaaaaaaaa", "bbbbbbbbbbb"


@pytest.fixture
def client(db_session, monkeypatch):
    @contextmanager
    def sessions():
        yield db_session

    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_job_sessions] = lambda: sessions
    monkeypatch.setattr(main, "JOB_POLL_S", 0.01)
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_a_new_link_is_queued_with_its_stepper(client, db_session):
    r = client.post("/ingest", json={"url": f"https://www.youtube.com/watch?v={A}&t=5s"})
    assert r.status_code == 202
    body = r.json()
    assert body["outcome"] == "queued" and body["youtube_video_id"] == A
    job = body["job"]
    assert job["status"] == "queued" and job["queue_position"] == 1
    assert [s["name"] for s in job["steps"]] == jobs.STAGE_NAMES
    assert job["worker_online"] is False
    row = db_session.get(main.IngestJobRow, job["job_id"])
    assert row.client_hash == hash_client("testclient")  # the IP, hashed


def test_the_same_video_again_joins_the_job(client):
    first = client.post("/ingest", json={"url": A}).json()["job"]["job_id"]
    again = client.post("/ingest", json={"url": f"https://youtu.be/{A}"})
    assert again.status_code == 200 and again.json()["outcome"] == "existing_job"
    assert again.json()["job"]["job_id"] == first


def test_a_video_already_in_raven_sends_you_to_it(client, db_session):
    video = make_video(db_session, make_channel(db_session))
    video.youtube_video_id = A
    make_chunk(db_session, video)
    r = client.post("/ingest", json={"url": A})
    assert r.status_code == 200 and r.json()["outcome"] == "existing_video"
    assert r.json()["job"] is None


@pytest.mark.parametrize(
    "url", ["https://vimeo.com/123", "hello", f"https://youtube.com/shorts/{A}"]
)
def test_not_a_youtube_video_is_a_400_with_the_reason(client, url):
    r = client.post("/ingest", json={"url": url})
    assert r.status_code == 400 and r.json()["detail"]


def test_a_second_new_video_the_same_day_is_a_429_with_retry_after(client):
    assert client.post("/ingest", json={"url": A}).status_code == 202
    r = client.post("/ingest", json={"url": B})
    assert r.status_code == 429
    assert r.json()["outcome"] == "limited" and r.json()["retry_at"]
    assert 0 < int(r.headers["Retry-After"]) <= 24 * 3600


def test_reading_a_job_and_the_recent_list(client, db_session):
    job_id = client.post("/ingest", json={"url": A}).json()["job"]["job_id"]
    assert client.get(f"/ingest/{job_id}").json()["status"] == "queued"
    assert client.get("/ingest/nope").status_code == 404
    assert [j["job_id"] for j in client.get("/ingest").json()] == [job_id]


def events(text):
    out = []
    for block in text.replace("\r\n", "\n").strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


def test_the_stream_sends_the_job_and_ends_when_it_is_done(client, db_session):
    job_id = client.post("/ingest", json={"url": A}).json()["job"]["job_id"]
    job = db_session.get(main.IngestJobRow, job_id)
    jobs.claim(db_session, "home")
    jobs.start_stage(db_session, job, "check")
    video = make_video(db_session, make_channel(db_session))
    jobs.finish(db_session, job, video.id)
    r = client.get(f"/ingest/{job_id}/events")
    got = events(r.text)
    assert [e for e, _ in got] == ["job", "done"]
    assert got[-1][1]["status"] == "done" and got[-1][1]["video_id"] == video.youtube_video_id
    assert got[-1][1]["title"] == video.title


def test_the_stream_of_an_unknown_job_is_a_404(client):
    assert client.get("/ingest/nope/events").status_code == 404


def test_the_stream_ends_on_its_own_after_the_time_limit(client, monkeypatch):
    job_id = client.post("/ingest", json={"url": A}).json()["job"]["job_id"]
    monkeypatch.setattr(main, "JOB_STREAM_MAX_S", 0)
    got = events(client.get(f"/ingest/{job_id}/events").text)
    assert [e for e, _ in got] == ["job"] and got[0][1]["status"] == "queued"
