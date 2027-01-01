"""Rate limits (L3): 10 paid questions per IP per day, the daily spend cap, /limits."""

from contextlib import contextmanager
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from raven import jobs, limits, traces
from raven.api.deps import get_answerer
from raven.api.fake import FakeAnswerer
from raven.api.main import app, get_job_sessions, get_limiter
from raven.config import get_settings
from raven.db import get_session
from raven.limits import Limiter
from raven.models import EpisodeBrief, Trace
from tests.factories import make_channel, make_chunk, make_video

pytestmark = pytest.mark.integration

ME = traces.hash_client("testclient")  # what TestClient's requests hash to
N = 0


def asked(db, cost=0.002, who=ME, when=None):
    global N
    N += 1
    row = traces.write_trace(
        db, {"id": f"t{N:05d}", "question": "q", "status": "answered", "cost_usd": cost}, "api", who
    )
    if when is not None:
        row.created_at = when
    db.flush()
    return row


@pytest.fixture
def client(db_session):
    @contextmanager
    def sessions():
        yield db_session

    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_job_sessions] = lambda: sessions
    app.dependency_overrides[get_limiter] = lambda: Limiter(sessions)
    app.dependency_overrides[get_answerer] = lambda: FakeAnswerer()
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def ask(client):
    return client.post("/ask", json={"question": "Does checking my score lower it?"})


def test_ten_paid_questions_then_a_429_with_when_it_resets(client, db_session):
    for _ in range(9):
        asked(db_session)
    assert ask(client).status_code == 200  # the 10th (FakeAnswerer writes no trace)
    asked(db_session)
    r = ask(client)
    assert r.status_code == 429
    assert "10 questions today" in r.json()["detail"] and r.json()["retry_at"]
    assert 0 < int(r.headers["Retry-After"]) <= 24 * 3600
    s = client.get("/ask/stream", params={"question": "x"})
    assert s.status_code == 429 and s.headers["content-type"].startswith("application/json")


def test_free_answers_and_other_ips_dont_count(db_session):
    for _ in range(10):
        asked(db_session, cost=0.0)  # cached: free
    for _ in range(10):
        asked(db_session, who="other" * 8)
    assert limits.check_question(db_session, ME).allowed


def test_yesterdays_questions_dont_count(db_session):
    yesterday = jobs.day_start() - timedelta(minutes=1)
    for _ in range(10):
        asked(db_session, when=yesterday)
    assert limits.check_question(db_session, ME).allowed


def test_the_daily_spend_cap_rests_the_demo(client, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "daily_spend_cap_usd", 0.05)
    asked(db_session, cost=0.03, who="someone" * 8)
    video = make_video(db_session, make_channel(db_session))
    db_session.add(
        EpisodeBrief(
            video_id=video.id,
            points=[],
            questions=[],
            prompt_version="v",
            model="m",
            inputs_hash="h",
            cost_usd=0.02,
        )
    )
    db_session.flush()
    assert limits.spend_today(db_session) == pytest.approx(0.05)
    r = ask(client)
    assert r.status_code == 503 and "resting" in r.json()["detail"]
    video.youtube_video_id = "bbbbbbbbbbb"  # a video already in Raven still opens while resting
    make_chunk(db_session, video)
    assert client.post("/ingest", json={"url": "bbbbbbbbbbb"}).json()["outcome"] == "existing_video"
    add = client.post("/ingest", json={"url": "aaaaaaaaaaa"})  # a new one doesn't
    assert add.status_code == 503
    assert jobs.active_job(db_session, "aaaaaaaaaaa") is None  # the job was not kept


def test_limits_off_allows_everything(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limits_enabled", False)
    for _ in range(20):
        asked(db_session)
    assert limits.check_question(db_session, ME).allowed
    assert jobs.submit(db_session, "aaaaaaaaaaa", ME).outcome == "queued"
    assert jobs.submit(db_session, "bbbbbbbbbbb", ME).outcome == "queued"  # no per-IP cap


def test_limits_endpoint_says_what_is_left(client, db_session):
    for _ in range(3):
        asked(db_session)
    body = client.get("/limits").json()
    assert body["enabled"] is True and body["questions_left"] == 7
    assert body["new_videos_left"] == 1 and body["resting"] is False and body["resets_at"]
    client.post("/ingest", json={"url": "aaaaaaaaaaa"})
    assert client.get("/limits").json()["new_videos_left"] == 0


def test_a_trace_row_counts_by_cost_not_by_status(db_session):
    row = asked(db_session, cost=0.004)
    row.status = "error"  # money was spent even though it failed
    db_session.flush()
    assert limits.paid_questions_today(db_session, ME) == 1
    assert db_session.get(Trace, row.id).cost_usd == 0.004
