from raven.api.schemas import AskResponse, Citation, Claim, Speaker, Usage, Validation
from raven.bench.answers import (
    Unanswerable,
    contains_quote,
    hits_gold,
    judge_answer,
    load_unanswerable,
    render_markdown,
    run_answers_benchmark,
    score_answer,
)
from raven.bench.metrics import GoldSpan
from raven.bench.questions import BenchQuestion

GOLD = [GoldSpan("v1", 100.0, 160.0)]
USAGE = Usage(model="gpt-4.1-mini", input_tokens=10, output_tokens=5, cost_usd=0.001, latency_ms=50)


def cite(cid, start, end, speaker="Bhavesh Jain", quote=None, video="v1"):
    return Citation(
        id=cid, video_id=video, video_title="t", channel="c", start=start, end=end,
        url="u", timestamp_label="00:00", quote=quote, excerpt="[X] words",
        speaker=Speaker(name=speaker, attribution="verified") if speaker else None,
    )  # fmt: skip


def response(citations=(), status="answered"):
    return AskResponse(
        answer_id="a", question="q", status=status, answer="ans",
        claims=[Claim(id=1, text="c", citation_ids=[c.id for c in citations])],
        citations=list(citations), validation=Validation(status="skipped"), usage=USAGE,
    )  # fmt: skip


def captions(video, start, end):
    return "Checking your own CIBIL score means checking your own financial health."


def test_gold_overlap_has_a_ten_second_margin():
    assert hits_gold("v1", 165.0, 170.0, GOLD)  # 5 s after the gold range
    assert not hits_gold("v1", 175.0, 180.0, GOLD)
    assert not hits_gold("other", 100.0, 160.0, GOLD)


def test_quote_containment_ignores_case_punctuation_and_tags():
    assert contains_quote(
        "checking your own CIBIL score, means [music] checking", captions(0, 0, 0)
    )
    assert not contains_quote("checking your own CIBIL wealth", captions(0, 0, 0))
    assert contains_quote("", "anything")


def test_citation_metrics():
    r = response([cite(1, 120, 130, quote="your own cibil score"), cite(2, 500, 510)])
    m = score_answer(r, GOLD, "Bhavesh Jain", captions)
    assert m["citation_hit"] == 1.0 and m["citation_precision"] == 0.5
    assert m["quote_verbatim"] == 1.0 and m["attribution_quote"] == 1.0
    assert m["abstention_false"] == 0.0


def test_attribution_counts_quotes_credited_to_someone_else():
    r = response([cite(1, 120, 130, speaker="Raj Shamani", quote="your own cibil score")])
    m = score_answer(r, GOLD, "Bhavesh", captions)
    assert m["attribution_quote"] == 0.0 and m["attribution_citation"] == 0.0
    assert "attribution_quote" not in score_answer(r, GOLD, "", captions)


def test_unanswerable_and_false_abstention():
    assert score_answer(response(status="abstained"), None, "", captions) == {
        "abstention_correct": 1.0
    }
    assert score_answer(response([cite(1, 1, 2)]), None, "", captions)["abstention_correct"] == 0.0
    assert score_answer(response(status="abstained"), GOLD, "", captions)["abstention_false"] == 1.0


def test_judge_parses_and_abstention_is_not_sent_to_the_model():
    calls = []

    def judge(system, user):
        calls.append(user)
        return {"correctness": 2, "faithfulness": 1, "reason": "ok"}

    out = judge_answer(judge, "q", "ref", response([cite(1, 120, 130)]))
    assert out == {"correctness": 2, "faithfulness": 1, "reason": "ok"} and "ref" in calls[0]
    assert judge_answer(judge, "q", "ref", response(status="abstained"))["correctness"] == 0
    assert len(calls) == 1
    assert judge_answer(lambda s, u: {"oops": 1}, "q", "r", response([cite(1, 1, 2)])) is None


def test_run_and_report(tmp_path):
    answerable = [BenchQuestion("q1", "What?", "ref", "fact", GOLD)]
    una = [Unanswerable("u1", "Nothing?")]
    answers = {"What?": response([cite(1, 120, 130)]), "Nothing?": response(status="abstained")}
    result = run_answers_benchmark(
        lambda q: answers[q],
        {"podcast": answerable, "unanswerable": una},
        captions,
        lambda s, u: {"correctness": 2, "faithfulness": 2, "reason": "r"},
    )
    assert [r.answerable for r in result.rows] == [True, False]
    assert result.agent_cost_usd == 0.002
    md = render_markdown(result)
    assert "abstention on unanswerable" in md and "| yes |" in md


def test_cost_cap_stops_the_run():
    qs = [BenchQuestion(f"q{i}", f"Q{i}?", "ref", "fact", GOLD) for i in range(5)]
    result = run_answers_benchmark(
        lambda q: response([cite(1, 120, 130)]), {"s": qs}, captions, None, max_cost_usd=0.0025
    )
    assert len(result.rows) == 3 and "cost cap" in result.config["stopped_early"]


def test_unanswerable_file_loads_and_skips_comments():
    rows = load_unanswerable("bench/unanswerable_questions.jsonl")
    assert len(rows) == 10 and all(r.question.endswith("?") for r in rows)
