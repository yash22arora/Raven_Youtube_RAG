"""The API contract: example JSONs match the pydantic models, the stream order is fixed."""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from raven.api.deps import get_answerer
from raven.api.fake import FakeAnswerer, fake_response
from raven.api.main import app
from raven.api.schemas import AskResponse, VideoDetail, VideoSummary

EXAMPLES = Path(__file__).resolve().parents[3] / "docs" / "api-examples"


def _events(text: str) -> list[tuple[str, dict]]:
    out = []
    for block in text.replace("\r\n", "\n").strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line)
        out.append((lines["event"], json.loads(lines["data"])))
    return out


def test_examples_validate_against_models():
    for name in ("ask-answered.json", "ask-abstained.json"):
        AskResponse.model_validate_json((EXAMPLES / name).read_text())
    for item in json.loads((EXAMPLES / "videos.json").read_text()):
        VideoSummary.model_validate(item)
    VideoDetail.model_validate_json((EXAMPLES / "video-detail.json").read_text())


def test_fake_answer_is_consistent():
    r = fake_response("Does checking my CIBIL score lower it?")
    ids = {c.id for c in r.citations}
    assert r.status == "answered" and r.citations
    assert all(set(c.citation_ids) <= ids for c in r.claims)
    assert all(f"[{i}]" in r.answer for i in ids)


def test_ask_answered_and_abstained():
    app.dependency_overrides[get_answerer] = lambda: FakeAnswerer()
    try:
        client = TestClient(app)
        ok = client.post("/ask", json={"question": "Is CIBIL checking harmful?"})
        no = client.post("/ask", json={"question": "best pasta recipe"})
        bad = client.post("/ask", json={"question": ""})
    finally:
        app.dependency_overrides.clear()
    assert ok.json()["status"] == "answered"
    assert no.json()["status"] == "abstained" and no.json()["citations"] == []
    assert bad.status_code == 422


def test_stream_event_order():
    app.dependency_overrides[get_answerer] = lambda: FakeAnswerer()
    try:
        r = TestClient(app).get("/ask/stream", params={"question": "CIBIL myth?"})
    finally:
        app.dependency_overrides.clear()
    events = _events(r.text)
    names = [n for n, _ in events]
    stages = [d["stage"] for n, d in events if n == "status"]
    assert stages == ["planning", "searching", "reading", "drafting", "validating", "done"]
    assert names[len(stages) :] == ["answer", "citation", "citation", "citation", "done"]
    final = AskResponse.model_validate(events[-1][1])
    assert events[len(stages)][1]["delta"] == final.answer


def test_stream_error_event():
    class Broken:
        def ask(self, *a, **k):
            raise RuntimeError("boom")

    app.dependency_overrides[get_answerer] = lambda: Broken()
    try:
        r = TestClient(app).get("/ask/stream", params={"question": "x"})
    finally:
        app.dependency_overrides.clear()
    assert _events(r.text) == [("error", {"message": "boom"})]


def test_get_answerer_switches_on_the_fake_flag(monkeypatch):
    from raven.api.deps import AgentAnswerer, get_answerer

    monkeypatch.setenv("RAVEN_FAKE_AGENT", "1")
    assert isinstance(get_answerer(), FakeAnswerer)
    monkeypatch.delenv("RAVEN_FAKE_AGENT")
    assert isinstance(get_answerer(), AgentAnswerer)


def test_agent_answerer_passes_stages_and_filters_to_the_agent(monkeypatch):
    from types import SimpleNamespace

    from raven.answers import factory
    from raven.api import deps

    seen = {}

    class FakeAgent:
        def ask(self, question, video_ids=None, speaker=None):
            seen.update(question=question, video_ids=video_ids, speaker=speaker)
            return fake_response(question)

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def commit(self):
            seen["committed"] = True

    def build(session, on_stage=None, **kw):
        seen["on_stage"] = on_stage
        return FakeAgent(), None, None

    monkeypatch.setattr(factory, "build_agent", build)
    monkeypatch.setattr(deps, "sessionmaker", lambda **kw: lambda: FakeSession())
    monkeypatch.setattr(deps, "get_engine", lambda: SimpleNamespace())
    out = deps.AgentAnswerer().ask("CIBIL?", ["v1"], "Raj", on_stage=print)
    assert out.status == "answered" and seen["committed"] and seen["on_stage"] is print
    assert (seen["video_ids"], seen["speaker"]) == (["v1"], "Raj")


def test_stream_has_one_done_status_even_if_the_agent_reports_done():
    class Chatty(FakeAnswerer):
        def ask(self, question, video_ids=None, speaker=None, on_stage=None, client_hash=None):
            response = super().ask(question, video_ids, speaker, on_stage)
            if on_stage:
                on_stage("done")
            return response

    app.dependency_overrides[get_answerer] = lambda: Chatty()
    try:
        r = TestClient(app).get("/ask/stream", params={"question": "CIBIL?"})
    finally:
        app.dependency_overrides.clear()
    stages = [d["stage"] for n, d in _events(r.text) if n == "status"]
    assert stages.count("done") == 1 and stages[-1] == "done"
