"""`bench answers`: ask the agent every golden question and score the answers.

Questions: the podcast and monologue golden sets (gold = time ranges) plus the unanswerable
set (`bench/unanswerable_questions.jsonl`, the right answer is "not discussed"). Per question:

  citation hit        some citation overlaps a gold range (plus or minus 10 s)
  citation precision  share of citations that overlap a gold range (plus or minus 10 s)
  attribution         questions with a gold `speaker`: of the quotes (and of all named citations)
                      the share credited to that person
  quote verbatim      share of quotes found in the cited caption text after normalising (a bench
                      measurement of its own; it is NOT the citation validator)
  abstention          unanswerable: correctly abstained; answerable: wrongly abstained
  judge               gpt-4.1-mini, frozen prompt (JUDGE_VERSION), cached: correctness 0-2 against
                      the reference answer and faithfulness 0-2 to the cited excerpts
  cost, tokens, latency

Means come with 95% bootstrap intervals over questions.
"""

import json
import random
import re
import statistics
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from raven.api.schemas import AskResponse
from raven.bench.metrics import GoldSpan, overlap_seconds
from raven.bench.stats import bootstrap_mean
from raven.llm import JSONModel, Usage, cost_usd
from raven.retrieval.tools import name_matches

JUDGE_VERSION = "judge_v1"
GOLD_PAD = 10.0
MVP_BAR = {
    "citation_hit": ("citation hit", 0.85),
    "quote_verbatim": ("quotes verbatim", 1.0),
    "attribution_quote": ("attribution accuracy (quotes)", 0.95),
    "abstention_correct": ("abstention on unanswerable", 0.8),
}

JUDGE_SYSTEM = """You grade an answer to a question about finance YouTube videos. You get the \
question, a reference answer written by a person who watched the video, the system's answer, \
and the transcript excerpts the system cited.

Return JSON: {"correctness": 0|1|2, "faithfulness": 0|1|2, "reason": str}

correctness (against the reference answer):
2 = says what the reference says, in substance; 1 = partly right (a key point is missing or one \
detail is wrong); 0 = wrong, off-topic, or says the topic is not discussed.
faithfulness (against the cited excerpts only):
2 = every statement in the answer is supported by the excerpts; 1 = mostly supported, with a \
detail that is not; 0 = a statement contradicts the excerpts or is not in them, or nothing is cited.
reason: one short sentence."""


@dataclass(frozen=True)
class Unanswerable:
    id: str
    question: str
    speaker: str = ""
    notes: str = ""


def load_unanswerable(path: str | Path) -> list[Unanswerable]:
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("//"):
            continue
        d = json.loads(line)
        out.append(Unanswerable(d["id"], d["question"], d.get("speaker", ""), d.get("notes", "")))
    return out


_WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)?", re.UNICODE)


def _words(text: str) -> list[str]:
    text = re.sub(r"\[[^\]]*\]|>>", " ", text.lower())
    return _WORD.findall(text)


def contains_quote(quote: str, caption_text: str) -> bool:
    """Bench measurement: the quote's words are a contiguous run of the caption text's words."""
    q, c = _words(quote), _words(caption_text)
    if not q:
        return True
    return any(c[i : i + len(q)] == q for i in range(len(c) - len(q) + 1))


def hits_gold(video_id: str, start: float, end: float, gold: Sequence[GoldSpan]) -> bool:
    return any(
        g.video_id == video_id
        and overlap_seconds(start, end, g.start - GOLD_PAD, g.end + GOLD_PAD) > 0
        for g in gold
    )


@dataclass
class AnswerRow:
    id: str
    set: str
    question: str
    answerable: bool
    status: str
    answer: str
    citations: list[dict]
    validation: str
    metrics: dict[str, float] = field(default_factory=dict)
    validation_issues: list[dict] = field(default_factory=list)  # claim_id, code, detail
    judge: dict | None = None
    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0


@dataclass
class AnswersResult:
    config: dict
    rows: list[AnswerRow] = field(default_factory=list)
    judge_cost_usd: float = 0.0

    def to_dict(self) -> dict:
        return {
            "config": self.config,
            "judge_cost_usd": self.judge_cost_usd,
            "rows": [asdict(r) for r in self.rows],
        }

    @property
    def agent_cost_usd(self) -> float:
        return sum(r.cost_usd for r in self.rows)

    @property
    def total_cost_usd(self) -> float:
        return self.agent_cost_usd + self.judge_cost_usd


def score_answer(
    response: AskResponse,
    gold: Sequence[GoldSpan] | None,
    speaker: str,
    caption_text: Callable[[str, float, float], str],
) -> dict[str, float]:
    """Per-question metrics (a key is absent when it does not apply to the question)."""
    out: dict[str, float] = {}
    abstained = response.status == "abstained"
    if gold is None:  # unanswerable
        out["abstention_correct"] = 1.0 if abstained else 0.0
        return out
    out["abstention_false"] = 1.0 if abstained else 0.0
    cites = response.citations
    flags = [hits_gold(c.video_id, c.start, c.end, gold) for c in cites]
    out["citation_hit"] = 1.0 if any(flags) else 0.0
    if cites:
        out["citation_precision"] = sum(flags) / len(cites)
    quotes = [c for c in cites if c.quote]
    if quotes:
        found = [
            contains_quote(c.quote or "", caption_text(c.video_id, c.start, c.end)) for c in quotes
        ]
        out["quote_verbatim"] = sum(found) / len(found)
    if speaker:
        if quotes:
            right = [c for c in quotes if c.speaker and name_matches(speaker, c.speaker.name)]
            out["attribution_quote"] = len(right) / len(quotes)
        named = [c for c in cites if c.speaker]
        if named:
            out["attribution_citation"] = sum(
                name_matches(speaker, c.speaker.name) for c in named if c.speaker
            ) / len(named)
    return out


def judge_answer(
    judge: JSONModel, question: str, reference: str, response: AskResponse
) -> dict | None:
    if response.status == "abstained":
        return {"correctness": 0, "faithfulness": None, "reason": "abstained"}
    excerpts = "\n\n".join(
        f"[{c.id}] {c.video_title} {c.timestamp_label}\n{c.excerpt}" for c in response.citations
    )
    user = (
        f"Question: {question}\n\nReference answer: {reference}\n\nSystem answer: "
        f"{response.answer}\n\nCited excerpts:\n{excerpts or '(none)'}"
    )
    raw = judge(JUDGE_SYSTEM, user)
    try:
        return {
            "correctness": int(raw["correctness"]),
            "faithfulness": int(raw["faithfulness"]),
            "reason": str(raw.get("reason", "")),
        }
    except (KeyError, TypeError, ValueError):
        return None


def run_answers_benchmark(
    ask: Callable[[str], AskResponse],
    sets: dict[str, Sequence[Any]],
    caption_text: Callable[[str, float, float], str],
    judge: JSONModel | None,
    judge_usage: Callable[[], Usage] | None = None,
    judge_model: str = "gpt-4.1-mini",
    max_cost_usd: float | None = None,
    config: dict | None = None,
    progress: Callable[[int, int, AnswerRow], None] | None = None,
) -> AnswersResult:
    """`sets`: name -> BenchQuestion list (answerable) or Unanswerable list."""
    result = AnswersResult(config={**(config or {}), "judge": JUDGE_VERSION})
    total = sum(len(v) for v in sets.values())
    for name, questions in sets.items():
        for q in questions:
            if max_cost_usd is not None and result.total_cost_usd > max_cost_usd:
                result.config["stopped_early"] = f"cost cap ${max_cost_usd:.2f} reached"
                return result
            response = ask(q.question)
            gold = getattr(q, "gold", None)
            row = AnswerRow(
                id=q.id,
                set=name,
                question=q.question,
                answerable=gold is not None,
                status=response.status,
                answer=response.answer,
                citations=[c.model_dump() for c in response.citations],
                validation=response.validation.status,
                validation_issues=[i.model_dump() for i in response.validation.issues],
                cost_usd=response.usage.cost_usd,
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
                latency_ms=response.usage.latency_ms,
            )
            row.metrics = score_answer(response, gold, getattr(q, "speaker", ""), caption_text)
            if gold is not None and judge is not None:
                before = judge_usage() if judge_usage else Usage()
                row.judge = judge_answer(judge, q.question, q.answer, response)
                if judge_usage:
                    after = judge_usage()
                    result.judge_cost_usd += (
                        cost_usd(
                            judge_model,
                            Usage(
                                after.input_tokens - before.input_tokens,
                                after.output_tokens - before.output_tokens,
                            ),
                        )
                        or 0.0
                    )
            result.rows.append(row)
            if progress:
                progress(len(result.rows), total, row)
    return result


# ------------------------------------------------------------------ report


def _vals(rows: Sequence[AnswerRow], key: str) -> list[float]:
    return [r.metrics[key] for r in rows if key in r.metrics]


def _ci(values: list[float]) -> str:
    if not values:
        return "-"
    mean, lo, hi = bootstrap_mean(values)
    return f"{mean:.3f} [{lo:.3f}, {hi:.3f}] (n={len(values)})"


def _judge_vals(rows: Sequence[AnswerRow], key: str) -> list[float]:
    return [
        r.judge[key] / 2 for r in rows if r.judge and r.judge.get(key) is not None
    ]  # scaled to 0..1


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(p * (len(ordered) - 1)))]


def summarize(result: AnswersResult) -> dict[str, Any]:
    answerable = [r for r in result.rows if r.answerable]
    una = [r for r in result.rows if not r.answerable]
    lat = [float(r.latency_ms) for r in result.rows]
    return {
        "citation_hit": _vals(answerable, "citation_hit"),
        "citation_precision": _vals(answerable, "citation_precision"),
        "quote_verbatim": _vals(answerable, "quote_verbatim"),
        "attribution_quote": _vals(answerable, "attribution_quote"),
        "attribution_citation": _vals(answerable, "attribution_citation"),
        "abstention_false": _vals(answerable, "abstention_false"),
        "abstention_correct": _vals(una, "abstention_correct"),
        "correctness": _judge_vals(answerable, "correctness"),
        "faithfulness": _judge_vals(answerable, "faithfulness"),
        "cost_per_q": [r.cost_usd for r in result.rows],
        "latency_p50": _pct(lat, 0.5),
        "latency_p95": _pct(lat, 0.95),
    }


def render_markdown(result: AnswersResult) -> str:
    s = summarize(result)
    out = ["# Answer benchmark", ""]
    out += [f"- {k}: {v}" for k, v in result.config.items()]
    out += [
        f"- answerable: {sum(r.answerable for r in result.rows)}, unanswerable: "
        f"{sum(not r.answerable for r in result.rows)}",
        f"- cost: agent ${result.agent_cost_usd:.4f} + judge ${result.judge_cost_usd:.4f} = "
        f"${result.total_cost_usd:.4f}",
        "",
        "## Results (mean, 95% bootstrap interval)",
        "",
        "| metric | value | MVP bar | met |",
        "|---|---|---|---|",
    ]
    rows = [
        ("citation_hit", "citation hit"),
        ("citation_precision", "citation precision"),
        ("quote_verbatim", "quotes verbatim"),
        ("attribution_quote", "attribution accuracy (quotes)"),
        ("attribution_citation", "attribution accuracy (named citations)"),
        ("abstention_correct", "abstention on unanswerable"),
        ("abstention_false", "false abstentions on answerable"),
        ("correctness", "judge correctness (0-1)"),
        ("faithfulness", "judge faithfulness (0-1)"),
    ]
    for key, label in rows:
        bar = MVP_BAR.get(key)
        vals = s[key]
        mean = sum(vals) / len(vals) if vals else None
        met = "-" if bar is None or mean is None else ("yes" if mean >= bar[1] else "NO")
        out.append(f"| {label} | {_ci(vals)} | {'>= ' + str(bar[1]) if bar else '-'} | {met} |")
    cost = s["cost_per_q"]
    out += [
        "",
        f"- cost per question: mean ${statistics.fmean(cost) if cost else 0:.5f}",
        f"- latency p50 / p95: {s['latency_p50']:.0f} / {s['latency_p95']:.0f} ms "
        "(cached answers are fast; read this only for an uncached run)",
        "- validation status counts: "
        + ", ".join(
            f"{k} {sum(r.validation == k for r in result.rows)}"
            for k in ("passed", "repaired", "skipped", "failed")
        ),
        "",
        "## Misses",
        "",
        "### Citation miss (answerable, answered, no citation near the gold)",
    ]
    out += [
        f"- {r.id}: {r.question}"
        for r in result.rows
        if r.answerable and r.metrics.get("citation_hit") == 0.0 and r.status == "answered"
    ] or ["- none"]
    out += ["", "### False abstention"]
    out += [
        f"- {r.id}: {r.question}" for r in result.rows if r.metrics.get("abstention_false")
    ] or ["- none"]
    out += ["", "### Answered an unanswerable question"]
    out += [
        f"- {r.id}: {r.question} -> {r.answer[:160]}"
        for r in result.rows
        if r.metrics.get("abstention_correct") == 0.0
    ] or ["- none"]
    return "\n".join(out) + "\n"


def write_judge_sample(result: AnswersResult, path: str | Path, n: int = 10, seed: int = 0) -> None:
    judged = [r for r in result.rows if r.judge and r.status == "answered"]
    sample = random.Random(seed).sample(judged, min(n, len(judged)))
    lines = [
        "# Judge sample",
        "",
        f"{len(sample)} random judgements ({JUDGE_VERSION}) to spot-check.",
        "",
    ]
    for r in sample:
        lines += [
            f"## {r.id}",
            f"**Question:** {r.question}",
            "",
            f"**Answer:** {r.answer}",
            "",
            *(
                f"- [{c['id']}] {c['timestamp_label']} "
                f"{c['speaker']['name'] if c['speaker'] else '?'}: {c['excerpt'][:300]}"
                for c in r.citations
            ),
            "",
            f"**Judge:** correctness {r.judge['correctness']}/2, faithfulness "
            f"{r.judge['faithfulness']}/2, reason: {r.judge['reason']}",
            "",
        ]
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def write_report(result: AnswersResult, out_dir: str | Path, tag: str = "answers") -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).astimezone().strftime("%Y%m%d-%H%M%S")
    path = out / f"{stamp}_{tag}.md"
    path.write_text(render_markdown(result), encoding="utf-8")
    (out / f"{stamp}_{tag}.json").write_text(
        json.dumps(result.to_dict(), indent=2, ensure_ascii=False), "utf-8"
    )
    write_judge_sample(result, out / "judge_sample.md")
    return path
