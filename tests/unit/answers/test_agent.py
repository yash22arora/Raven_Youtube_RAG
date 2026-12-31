"""The agent graph with a fake model and fake tools: no OpenAI, no database."""

from types import SimpleNamespace

import pytest

from raven.answers import agent as agent_mod
from raven.answers import validate as validator
from raven.answers.agent import Agent
from raven.answers.prompts import ABSTAIN_TEXT, DRAFT_SYSTEM, PLAN_SYSTEM, REPAIR_SYSTEM
from raven.llm import Usage
from raven.retrieval.types import SpeakerRef
from tests.unit.answers.conftest import BHAVESH, RAJ, VIDEO, _build

PEOPLE = {
    RAJ: SpeakerRef(RAJ, "verified", "host"),
    BHAVESH: SpeakerRef(BHAVESH, "verified", "guest"),
}
QUOTE = "checking your own CIBIL score regularly have no impact"


class FakeModel:
    """Answers by prompt: plan / draft / repair come from scripted lists. Counts tokens."""

    model = "gpt-4.1-mini"

    def __init__(self, plan=None, drafts=(), tokens=(100, 50)):
        self.plan = plan if plan is not None else {"searches": [{"query": "cibil myth"}]}
        self.drafts = list(drafts)
        self.tokens = tokens
        self.calls: list[tuple[str, str]] = []
        self.usage = Usage()

    def __call__(self, system, user):
        self.calls.append((system, user))
        self.usage = Usage(
            self.usage.input_tokens + self.tokens[0], self.usage.output_tokens + self.tokens[1]
        )
        if system == PLAN_SYSTEM:
            return self.plan
        assert system in (DRAFT_SYSTEM, REPAIR_SYSTEM)
        return self.drafts.pop(0)

    def systems(self):
        return [s for s, _ in self.calls]


class FakeTools:
    def __init__(self, hits=None):
        self.hits = (
            [SimpleNamespace(video_id=VIDEO, start=883.9, end=935.8)] if hits is None else hits
        )
        self.searches: list[tuple] = []
        self.evidence_calls: list[tuple] = []

    def search(self, query, k, video_ids, speaker):
        self.searches.append((query, k, video_ids, speaker))
        return self.hits

    def evidence(self, video_id, start, end, with_exchange):
        self.evidence_calls.append((video_id, start, end, with_exchange))
        ev = _build(start, end)
        info = {
            "title": "How Credit Scores Shape Your Financial Future",
            "channel": "Raj Shamani",
            "people": PEOPLE,
            "exchange": ev.exchanges[0] if with_exchange else None,
        }
        return ev, info


def draft(*claims, abstain=False):
    return {"abstain": abstain, "claims": list(claims)}


def good_claims():
    return draft(
        {
            "text": "Raj Shamani asked whether checking your own score lowers it.",
            "citations": [
                {"evidence": 1, "start": 883.9, "end": 895.0, "speaker": RAJ, "quote": None}
            ],
        },
        {
            "text": "Bhavesh Jain said checking it regularly has no impact.",
            "citations": [
                {"evidence": 1, "start": 929.2, "end": 935.0, "speaker": BHAVESH, "quote": QUOTE}
            ],
        },
    )


def run(model, tools=None, validation="off", **kw):
    tools = tools or FakeTools()
    stages: list[str] = []
    a = Agent(model, tools, validation=validation, on_stage=stages.append)
    response = a.ask("Does checking my CIBIL score lower it?", **kw)
    return response, tools, stages


def test_full_run_builds_a_cited_answer():
    model = FakeModel(drafts=[good_claims()])
    r, tools, stages = run(model)
    assert r.status == "answered" and r.validation.status == "skipped"
    assert stages == ["planning", "searching", "reading", "drafting", "validating", "done"]
    assert [c.id for c in r.claims] == [1, 2] and [c.citation_ids for c in r.claims] == [[1], [2]]
    assert r.answer.endswith("has no impact. [2]") and "[1]" in r.answer
    first, second = r.citations
    assert first.speaker.name == RAJ and first.speaker.attribution == "verified"
    assert second.speaker.name == BHAVESH and second.quote == QUOTE
    assert second.url.endswith("t=929s") and second.timestamp_label == "15:29"
    assert "[Bhavesh Jain]" in second.excerpt and "[Raj Shamani]" not in second.excerpt
    assert r.usage.input_tokens == 200 and r.usage.cost_usd > 0
    assert tools.searches == [("cibil myth", 8, None, None)]
    assert model.systems() == [PLAN_SYSTEM, DRAFT_SYSTEM]


def test_evidence_in_the_prompt_is_numbered_speaker_tagged_and_timed():
    model = FakeModel(drafts=[good_claims()])
    run(model)
    user = model.calls[1][1]
    assert "[E1]" in user and "[Raj Shamani 883.9-" in user and "[Bhavesh Jain 895.0-" in user


def test_a_citation_is_clamped_to_what_was_read_and_bad_citations_are_dropped():
    bad = draft(
        {
            "text": "x",
            "citations": [
                {"evidence": 1, "start": 100.0, "end": 5000.0, "speaker": None, "quote": None},
                {"evidence": 9, "start": 900.0, "end": 910.0},
                {"evidence": 1, "start": "oops", "end": 910.0},
            ],
        }
    )
    r, *_ = run(FakeModel(drafts=[bad]))
    (c,) = r.citations
    assert (c.start, c.end) == (883.9, 935.8)


def test_missing_speaker_credit_shows_the_person_who_holds_the_span():
    d = draft(
        {"text": "y", "citations": [{"evidence": 1, "start": 920.0, "end": 934.0, "speaker": None}]}
    )
    r, *_ = run(FakeModel(drafts=[d]))
    assert r.citations[0].speaker.name == BHAVESH


def test_unknown_credited_name_is_not_shown():
    d = draft(
        {
            "text": "z",
            "citations": [{"evidence": 1, "start": 920.0, "end": 934.0, "speaker": "Somebody"}],
        }
    )
    r, *_ = run(FakeModel(drafts=[d]))
    assert r.citations[0].speaker is None


def test_auto_validation_uses_the_validator_once_it_is_written():
    r, *_ = run(FakeModel(drafts=[good_claims()]), validation="auto")
    assert r.status == "answered" and r.validation.status == "passed"


def test_on_validation_raises_until_implemented(monkeypatch):
    monkeypatch.setattr(validator, "validate", _raises)
    with pytest.raises(NotImplementedError):
        run(FakeModel(drafts=[good_claims()]), validation="on")


def _raises(*a, **k):
    raise NotImplementedError


def verdicts(claims, failing=(), code="V3"):
    detail = {"V3": "quote not found", "V4": "quote sits in lines said by Raj Shamani"}[code]
    return [
        validator.ClaimVerdict(
            c.id,
            c.id not in failing,
            [validator.Issue(code, detail)] if c.id in failing else [],
        )
        for c in claims
    ]


def test_passed_when_the_validator_accepts_everything(monkeypatch):
    monkeypatch.setattr(validator, "validate", lambda claims, ev, tolerance=2.0: verdicts(claims))
    r, *_ = run(FakeModel(drafts=[good_claims()]), validation="on")
    assert r.status == "answered" and r.validation.status == "passed" and not r.validation.issues


def test_one_repair_with_the_issue_codes_then_ok(monkeypatch):
    seen = []

    def fake_validate(claims, evidence, tolerance=2.0):
        seen.append(len(claims))
        return verdicts(claims, failing={2} if len(seen) == 1 else ())

    monkeypatch.setattr(validator, "validate", fake_validate)
    model = FakeModel(drafts=[good_claims(), good_claims()])
    r, *_ = run(model, validation="on")
    assert model.systems() == [PLAN_SYSTEM, DRAFT_SYSTEM, REPAIR_SYSTEM]
    assert "V3 quote not found" in model.calls[2][1]
    assert r.status == "answered" and r.validation.status == "repaired" and len(r.claims) == 2


def test_claims_still_failing_after_the_repair_are_dropped(monkeypatch):
    monkeypatch.setattr(
        validator, "validate", lambda claims, ev, tolerance=2.0: verdicts(claims, failing={1})
    )
    model = FakeModel(drafts=[good_claims(), good_claims()])
    r, *_ = run(model, validation="on")
    assert model.systems().count(REPAIR_SYSTEM) == 1  # repaired once, not twice
    assert r.status == "answered" and [c.id for c in r.claims] == [2]
    assert r.validation.status == "repaired"
    assert [(i.claim_id, i.code) for i in r.validation.issues] == [(1, "V3")]


def test_everything_failing_abstains_with_validation_failed(monkeypatch):
    monkeypatch.setattr(
        validator,
        "validate",
        lambda claims, ev, tolerance=2.0: verdicts(claims, failing={1, 2}, code="V4"),
    )
    r, *_ = run(FakeModel(drafts=[good_claims(), good_claims()]), validation="on")
    assert r.status == "abstained" and r.answer == ABSTAIN_TEXT and r.citations == []
    assert r.validation.status == "failed" and r.validation.issues


def test_the_model_can_abstain():
    model = FakeModel(drafts=[draft(abstain=True)])
    r, *_ = run(model)
    assert (r.status, r.answer, r.claims, r.citations) == ("abstained", ABSTAIN_TEXT, [], [])


def test_no_hits_abstains_without_drafting():
    model = FakeModel()
    r, *_ = run(model, FakeTools(hits=[]))
    assert r.status == "abstained" and model.systems() == [PLAN_SYSTEM]


def test_cost_guard_stops_and_abstains():
    # 5M input tokens at $0.40/M = $2 on the first call: far over the $0.01 cap
    model = FakeModel(drafts=[good_claims()], tokens=(5_000_000, 0))
    r, tools, _ = run(model)
    assert r.status == "abstained" and model.systems() == [PLAN_SYSTEM]
    assert tools.searches == []


def test_tool_calls_are_capped():
    plan = {"searches": [{"query": f"q{i}"} for i in range(5)], "exchange": True}
    hits = [
        SimpleNamespace(video_id=VIDEO, start=883.9 + i * 100, end=900.0 + i * 100)
        for i in range(6)
    ]
    tools = FakeTools(hits=hits)
    run(FakeModel(plan=plan, drafts=[good_claims()]), tools)
    assert len(tools.searches) == agent_mod.MAX_SEARCHES
    assert len(tools.evidence_calls) <= agent_mod.READ_HITS
    assert sum(c[3] for c in tools.evidence_calls) <= 2


def test_request_filters_reach_the_tools_and_override_the_plan_speaker():
    plan = {"searches": [{"query": "q", "speaker": "Somebody"}]}
    r, tools, _ = run(
        FakeModel(plan=plan, drafts=[good_claims()]), video_ids=[VIDEO], speaker="Bhavesh Jain"
    )
    assert tools.searches == [("q", 8, [VIDEO], "Bhavesh Jain")]
    assert r.status == "answered"


def test_a_plan_without_searches_falls_back_to_the_question():
    r, tools, _ = run(FakeModel(plan={}, drafts=[good_claims()]))
    assert tools.searches[0][0] == "Does checking my CIBIL score lower it?"
    assert r.status == "answered"


def test_a_quote_that_is_not_word_for_word_loses_the_quote_not_the_claim(monkeypatch):
    """Claim 2 fails only V3, before and after the repair: it stays, without the quote and
    without the speaker credit the quote carried; the card names whoever holds the lines."""
    monkeypatch.setattr(
        validator, "validate", lambda claims, ev, tolerance=2.0: verdicts(claims, failing={2})
    )
    r, *_ = run(FakeModel(drafts=[good_claims(), good_claims()]), validation="on")
    assert r.status == "answered" and [c.id for c in r.claims] == [1, 2]
    second = r.citations[1]
    assert second.quote is None and second.speaker.name == BHAVESH  # 929-935 s is all Bhavesh
    assert r.validation.status == "repaired"
    assert r.validation.issues[0].detail.endswith("(quote removed, claim kept)")


def test_someone_elses_words_still_drop_the_claim(monkeypatch):
    monkeypatch.setattr(
        validator,
        "validate",
        lambda claims, ev, tolerance=2.0: verdicts(claims, failing={2}, code="V4"),
    )
    r, *_ = run(FakeModel(drafts=[good_claims(), good_claims()]), validation="on")
    assert [c.id for c in r.claims] == [1] and r.validation.status == "repaired"


def test_an_uncredited_quote_is_credited_to_whoever_said_it_not_the_span_majority():
    """910-935 s is mostly Bhavesh, but the quoted words are Raj's question (913.6-916.7)."""
    d = draft(
        {
            "text": "Raj asked whether it affects the score.",
            "citations": [
                {
                    "evidence": 1,
                    "start": 910.0,
                    "end": 935.0,
                    "speaker": None,
                    "quote": "So it doesn't affect my credit score at all, right?",
                }
            ],
        }
    )
    r, *_ = run(FakeModel(drafts=[d]))
    assert r.citations[0].speaker.name == RAJ


def test_an_uncredited_quote_across_two_speakers_names_nobody():
    d = draft(
        {
            "text": "x",
            "citations": [
                {
                    "evidence": 1,
                    "start": 910.0,
                    "end": 935.0,
                    "speaker": None,
                    "quote": "at all, right? No, it doesn't.",
                }
            ],
        }
    )
    r, *_ = run(FakeModel(drafts=[d]))
    assert r.citations[0].speaker is None


def test_a_copied_unknown_tag_is_no_credit_not_a_name():
    d = draft(
        {
            "text": "y",
            "citations": [{"evidence": 1, "start": 920.0, "end": 934.0, "speaker": "unknown"}],
        }
    )
    r, *_ = run(FakeModel(drafts=[d]))
    assert r.claims and r.citations[0].speaker.name == BHAVESH  # the span's holder, as uncredited


def test_the_trace_records_every_step_with_its_timing_and_what_it_decided(monkeypatch):
    seen = []

    def fake_validate(claims, evidence, tolerance=2.0):
        seen.append(len(claims))
        return verdicts(claims, failing={2} if len(seen) == 1 else ())

    monkeypatch.setattr(validator, "validate", fake_validate)
    tools = FakeTools()
    a = Agent(FakeModel(drafts=[good_claims(), good_claims()]), tools, validation="on")
    r = a.ask("Does checking my CIBIL score lower it?")
    t = a.last_trace
    assert t["id"] == r.answer_id and t["status"] == "answered"
    assert t["validation_status"] == "repaired" and t["cost_usd"] == r.usage.cost_usd
    names = [s["step"] for s in t["steps"]]
    assert names == ["plan", "act", "draft", "validate", "repair", "validate", "finalize"]
    assert all(isinstance(s["ms"], int) and s["ms"] >= 0 for s in t["steps"])
    act = t["steps"][1]
    assert act["searches"][0]["query"] == "cibil myth" and act["searches"][0]["hits"]
    assert act["read"] and act["tool_calls"] == 2  # one search, one read
    first_validate = t["steps"][3]
    assert [v[1] for v in first_validate["verdicts"]] == [True, False]
    assert len(t["citations"]) == 2 and t["citations"][1][3] == BHAVESH


def test_an_abstention_is_traced_too():
    a = Agent(FakeModel(drafts=[]), FakeTools(hits=[]), validation="off")
    a.ask("Anything?")
    assert a.last_trace["status"] == "abstained"
    assert a.last_trace["steps"][-1]["step"] == "abstain"
