"""Traces end to end: storing, hashing the client, counting for rate limits, the API and CLI."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from raven import cli as cli_mod
from raven import traces
from raven.api.deps import get_answerer
from raven.api.fake import FakeAnswerer
from raven.api.main import app
from raven.cli import app as cli
from raven.models import Trace

pytestmark = pytest.mark.integration


def trace(id="t1", status="answered", cost=0.002, issues=()):
    return {
        "id": id,
        "question": "Does checking my CIBIL score lower it?",
        "video_ids": ["YRCwfsryyLg"],
        "speaker": None,
        "status": status,
        "validation_status": "passed",
        "model": "gpt-4.1-mini",
        "prompt_version": "answer_v2",
        "input_tokens": 3000,
        "output_tokens": 300,
        "cost_usd": cost,
        "latency_ms": 4200,
        "plan": {"searches": [{"query": "cibil myth"}]},
        "steps": [{"step": "plan", "ms": 900}],
        "citations": [["YRCwfsryyLg", 929.0, 936.0, "Bhavesh Jain"]],
        "issues": [{"code": c, "claim_id": 1, "message": "x"} for c in issues],
    }


def test_the_client_is_a_salted_hash_never_the_ip(monkeypatch):
    h = traces.hash_client("203.0.113.7")
    assert h and len(h) == 64 and "203.0.113.7" not in h
    assert h == traces.hash_client("203.0.113.7") != traces.hash_client("203.0.113.8")
    assert traces.hash_client(None) is None


def test_forwarded_for_is_only_trusted_behind_a_proxy(monkeypatch):
    assert traces.client_ip("10.0.0.1", "1.2.3.4, 10.0.0.1") == "10.0.0.1"
    monkeypatch.setattr(traces.get_settings(), "trust_proxy", True)
    assert traces.client_ip("10.0.0.1", "1.2.3.4, 10.0.0.1") == "1.2.3.4"
    assert traces.client_ip("10.0.0.1", None) == "10.0.0.1"


def test_a_trace_is_stored_and_counted_per_client_and_for_spend(db_session):
    me, other = traces.hash_client("1.1.1.1"), traces.hash_client("2.2.2.2")
    traces.write_trace(db_session, trace("a", cost=0.002), "api", me)
    traces.write_trace(db_session, trace("b", cost=0.003), "api", me)
    traces.write_trace(db_session, trace("c", cost=0.001), "api", other)
    row = db_session.get(Trace, "a")
    assert row.client_hash == me and row.status == "answered" and row.latency_ms == 4200
    assert row.detail["steps"][0]["step"] == "plan" and row.detail["citations"]
    today = traces.start_of_day()
    assert traces.questions_since(db_session, me, today) == 2
    assert traces.questions_since(db_session, other, today) == 1
    assert traces.spend_since(db_session, today) == pytest.approx(0.006)
    tomorrow = datetime.now(UTC) + timedelta(days=1)
    assert traces.questions_since(db_session, me, tomorrow) == 0


def test_an_error_is_traced_with_its_message(db_session):
    bare = {"question": "q", "video_ids": None, "speaker": None}
    row = traces.write_trace(db_session, bare, "api", None, error="RuntimeError('boom')")
    assert row.status == "error" and row.error == "RuntimeError('boom')" and row.id


def test_stats_sums_outcomes_cost_latency_and_issues(db_session):
    traces.write_trace(db_session, trace("a", issues=("V3",)), "api", "x")
    traces.write_trace(db_session, trace("b", status="abstained", issues=("V3", "V4")), "cli")
    s = traces.stats(db_session, traces.since_hours(1))
    assert s["questions"] == 2 and s["clients"] == 1
    assert s["by_status"] == {"answered": 1, "abstained": 1}
    assert s["by_source"] == {"api": 1, "cli": 1}
    assert s["issues"] == {"V3": 2, "V4": 1} and s["latency_ms_p50"] == 4200


def test_the_api_passes_a_hashed_client_to_the_answerer():
    seen = {}

    class Spy(FakeAnswerer):
        def ask(self, question, video_ids=None, speaker=None, on_stage=None, client_hash=None):
            seen["client"] = client_hash
            return super().ask(question, video_ids, speaker, on_stage)

    app.dependency_overrides[get_answerer] = lambda: Spy()
    try:
        r = TestClient(app).post("/ask", json={"question": "Does checking my score lower it?"})
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 200
    assert seen["client"] == traces.hash_client("testclient")


def test_cli_lists_shows_and_sums_traces(db_session, monkeypatch):
    traces.write_trace(db_session, trace("abc123"), "cli")

    @contextmanager
    def fake_session():
        yield db_session

    monkeypatch.setattr(cli_mod, "open_session", fake_session)
    runner = CliRunner()
    out = runner.invoke(cli, ["traces", "list"])
    assert out.exit_code == 0 and "abc123" in out.stdout and "answered" in out.stdout
    shown = runner.invoke(cli, ["traces", "show", "abc123"])
    assert shown.exit_code == 0 and '"steps"' in shown.stdout and "cibil myth" in shown.stdout
    assert runner.invoke(cli, ["traces", "show", "nope"]).exit_code == 1
    stats = runner.invoke(cli, ["traces", "stats"])
    assert stats.exit_code == 0 and '"questions": 1' in stats.stdout
