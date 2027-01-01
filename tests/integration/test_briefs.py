"""Building a brief end to end on the real CIBIL stretch of `YRCwfsryyLg` (fake model and fake
answerer; the citation validator and the database are real)."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from raven.api.main import app
from raven.briefs.build import BriefBuilder, brief_state, build_and_store
from raven.briefs.prompts import PICK_SYSTEM, SECTION_SYSTEM
from raven.db import get_session
from raven.llm import Usage
from raven.models import EpisodeBrief
from tests.factories import load_cibil_episode, make_chunk

pytestmark = pytest.mark.integration

RAJ, BHAVESH = "Raj Shamani", "Bhavesh Jain"
QUOTE = "checking your own CIBIL score regularly have no impact"


class FakeModel:
    model = "gpt-4.1-mini"

    def __init__(self, section=None, pick=None, tokens=(1000, 200)):
        self.section = section
        self.pick = pick
        self.tokens = tokens
        self.calls: list[tuple[str, str]] = []
        self.usage = Usage()

    def __call__(self, system, user):
        self.calls.append((system, user))
        self.usage = Usage(
            self.usage.input_tokens + self.tokens[0], self.usage.output_tokens + self.tokens[1]
        )
        if system == SECTION_SYSTEM:
            return self.section
        assert system.startswith(PICK_SYSTEM.split("{")[0][:40])
        return self.pick


def section_answer():
    return {
        "points": [
            {  # right: Bhavesh's own words, credited to him
                "text": "Bhavesh Jain said checking your own score regularly has no impact.",
                "citations": [{"start": 929.0, "end": 936.0, "speaker": BHAVESH, "quote": QUOTE}],
            },
            {  # wrong: the same words credited to Raj (V4) -> dropped
                "text": "Raj Shamani said checking has no impact.",
                "citations": [{"start": 929.0, "end": 936.0, "speaker": RAJ, "quote": QUOTE}],
            },
            {  # inexact quote only (V3) -> kept without the quote
                "text": "Bhavesh Jain called it the biggest myth.",
                "citations": [
                    {
                        "start": 895.0,
                        "end": 900.0,
                        "speaker": BHAVESH,
                        "quote": "it is truly the biggest myth of all",
                    }
                ],
            },
        ],
        "questions": [
            {"question": "Does checking my own CIBIL score lower it?", "start": 881, "end": 936},
            {"question": "What is the unanswerable thing?", "start": 940, "end": 950},
        ],
    }


def answered(question, video_ids):
    ok = question.startswith("Does checking")
    return SimpleNamespace(
        status="answered" if ok else "abstained",
        citations=[object()] if ok else [],
        usage=SimpleNamespace(cost_usd=0.002),
    )


@pytest.fixture
def episode(db_session):
    video = load_cibil_episode(db_session)
    make_chunk(db_session, video, "q and a", 0, 839.0, 913.0, "turns_v2")
    make_chunk(db_session, video, "answer", 1, 913.0, 963.0, "turns_v2")
    return video


def test_build_validates_points_preanswers_questions_and_stores_the_brief(db_session, episode):
    model = FakeModel(
        section=section_answer(),
        pick={
            "headline": "Bhavesh Jain on credit scores.",
            "points": ["P2", "P1", "P99"],
            "questions": ["Q1", "Q2"],
        },
    )
    state, row = build_and_store(db_session, episode, BriefBuilder(model, answered))
    assert state == "built" and isinstance(row, EpisodeBrief)
    assert [s for s, _ in model.calls] == [SECTION_SYSTEM, model.calls[1][0]]  # 1 section + pick
    texts = [p["text"] for p in row.points]
    assert texts == [  # in time order; the Raj-credited point never made it
        "Bhavesh Jain called it the biggest myth.",
        "Bhavesh Jain said checking your own score regularly has no impact.",
    ]
    salvaged, right = row.points
    assert salvaged["citations"][0]["quote"] is None
    assert right["citations"][0]["quote"] == QUOTE
    assert right["citations"][0]["speaker"]["name"] == BHAVESH
    assert right["citations"][0]["speaker"]["attribution"] == "verified"
    assert right["citations"][0]["url"].endswith("t=929s")
    assert [q["question"] for q in row.questions] == ["Does checking my own CIBIL score lower it?"]
    assert row.headline == "Bhavesh Jain on credit scores."
    st = row.stats
    assert (st["points_drafted"], st["points_valid"], st["points_salvaged"]) == (3, 1, 1)
    assert st["questions_answered"] == 1 and st["preanswered"] is True
    assert row.cost_usd > 0.004  # two model calls + two pre-answers at $0.002
    assert brief_state(db_session, episode, "gpt-4.1-mini") == "fresh"


def test_a_fresh_brief_is_kept_and_a_stale_one_rebuilt(db_session, episode):
    model = FakeModel(section=section_answer(), pick={"points": [], "questions": []})
    builder = BriefBuilder(model, None)
    assert build_and_store(db_session, episode, builder)[0] == "built"
    assert build_and_store(db_session, episode, builder)[0] == "fresh"
    assert len(model.calls) == 2
    row = db_session.get(EpisodeBrief, episode.id)
    row.inputs_hash = "x" * 64  # e.g. a speaker renamed since
    assert brief_state(db_session, episode, "gpt-4.1-mini") == "stale"
    assert build_and_store(db_session, episode, builder)[0] == "built"


def test_pick_falls_back_to_the_first_candidates_when_it_returns_nothing(db_session, episode):
    model = FakeModel(section=section_answer(), pick={})
    _, row = build_and_store(db_session, episode, BriefBuilder(model, None, points=1, questions=5))
    assert len(row.points) == 1 and row.headline is None
    assert len(row.questions) == 2 and row.stats["preanswered"] is False


def test_the_cost_guard_stops_reading_sections(db_session, episode):
    episode.chapters = [
        {"start": 839.0, "end": 900.0, "title": "Myth"},
        {"start": 900.0, "end": 963.0, "title": "Answer"},
    ]
    db_session.flush()
    model = FakeModel(section={"points": [], "questions": []}, pick={}, tokens=(100_000, 0))
    builder = BriefBuilder(model, None, max_cost_usd=0.01, parallel=1)
    _, row = build_and_store(db_session, episode, builder)
    assert row.stats["sections"] == 2 and row.stats["sections_read"] == 1
    assert row.stats["stopped_early"] is True


def test_in_parallel_the_cost_guard_is_checked_between_waves(db_session, episode):
    episode.chapters = [
        {"start": 839.0, "end": 900.0, "title": "Myth"},
        {"start": 900.0, "end": 963.0, "title": "Answer"},
    ]
    db_session.flush()
    model = FakeModel(section={"points": [], "questions": []}, pick={}, tokens=(100_000, 0))
    builder = BriefBuilder(model, None, max_cost_usd=0.01, parallel=2)
    _, row = build_and_store(db_session, episode, builder)
    # both sections go out in the first wave, before any cost is known: the guard can only
    # stop the next wave (so a brief may overshoot its cap by up to one wave of calls)
    assert row.stats["sections"] == 2 and row.stats["sections_read"] == 2
    assert row.stats["stopped_early"] is False


def test_parallel_and_in_order_builds_give_the_same_brief(db_session, episode):
    episode.chapters = [
        {"start": 839.0, "end": 900.0, "title": "Myth"},
        {"start": 900.0, "end": 963.0, "title": "Answer"},
    ]
    db_session.flush()
    rows = []
    for parallel in (1, 4):
        model = FakeModel(
            section=section_answer(), pick={"points": ["P1", "P3"], "questions": ["Q2"]}
        )
        rows.append(
            build_and_store(
                db_session, episode, BriefBuilder(model, answered, parallel=parallel), redo=True
            )[1]
        )
        rows[-1] = (rows[-1].headline, rows[-1].points, rows[-1].questions)
    assert rows[0] == rows[1]


def test_the_api_serves_the_brief(db_session, episode):
    from raven.api.deps import get_answerer
    from raven.api.fake import FakeAnswerer

    model = FakeModel(section=section_answer(), pick={"points": ["P1"], "questions": ["Q1"]})
    build_and_store(db_session, episode, BriefBuilder(model, answered))
    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_answerer] = lambda: FakeAnswerer()
    try:
        client = TestClient(app)
        detail = client.get(f"/videos/{episode.youtube_video_id}").json()
        listing = client.get("/videos").json()
    finally:
        app.dependency_overrides.clear()
    brief = detail["brief"]
    assert detail["has_brief"] is True
    assert brief["points"][0]["citations"][0]["speaker"]["name"] == BHAVESH
    q = brief["questions"][0]
    assert q["timestamp_label"] == "14:41" and q["url"].endswith("t=881s")
    assert next(v for v in listing if v["video_id"] == episode.youtube_video_id)["has_brief"]


def test_a_long_quote_is_dropped_but_the_point_kept(db_session, episode):
    long_quote = " ".join(["word"] * 31)
    answer = {
        "points": [
            {
                "text": "Bhavesh Jain explained it at length.",
                "citations": [
                    {"start": 929.0, "end": 936.0, "speaker": BHAVESH, "quote": long_quote}
                ],
            }
        ],
        "questions": [],
    }
    model = FakeModel(section=answer, pick={"points": ["P1"], "questions": []})
    _, row = build_and_store(db_session, episode, BriefBuilder(model, None))
    assert len(row.points) == 1 and row.points[0]["citations"][0]["quote"] is None
    assert row.stats["points_valid"] == 1  # no quote left to fail V3
