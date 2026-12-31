"""The answering agent: plan -> act -> draft -> validate -> (repair once) -> finalize | abstain.

A LangGraph graph over a small mutable `Run`. The model never writes free text that reaches the
user: it returns structured claims with citations, and the answer text is assembled from those
claims. With the validator on, a claim that fails it is repaired once and then dropped, so a
quote that is not in the captions is never shown.

  plan      the model picks search queries, an optional speaker filter, and whether the question
            is about a conversation (then the top hit's exchange is fetched too)
  act       runs the tools, at most MAX_TOOL_CALLS (2 searches, 2 exchanges, 1 read of the top
            hits' speaker-tagged lines); no model calls here
  draft     the model writes claims + citations from the numbered evidence
  validate  `raven.answers.validate.validate` per `answer_validation` (off / on / auto)
  repair    one retry that shows the model the issue codes; failing claims are then dropped
  finalize  an `AskResponse` (raven.api.schemas); abstain when nothing is left

A question that has cost more than `answer_max_cost_usd` stops and abstains.
"""

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph

from raven.answers import validate as validator
from raven.answers.evidence import evidence_from_context
from raven.answers.prompts import (
    ABSTAIN_TEXT,
    DRAFT_SYSTEM,
    PLAN_SYSTEM,
    PROMPT_VERSION,
    REPAIR_SYSTEM,
)
from raven.api.schemas import (
    AskResponse,
    Claim,
    Speaker,
    Usage,
    Validation,
    ValidationIssue,
)
from raven.api.schemas import Citation as CitationOut
from raven.citations import format_timestamp, youtube_timestamp_url
from raven.config import get_settings
from raven.llm import JSONModel, cost_usd
from raven.llm import Usage as TokenUsage
from raven.retrieval.types import ExchangeView

MAX_TOOL_CALLS = 6
MAX_SEARCHES = 2
READ_HITS = 4
SEARCH_K = 8
MAX_CLAIMS = 4
# After the repair, a claim that fails ONLY because its quote isn't word for word in the cited
# lines (V3) keeps its claim and citation, without the quote and without the speaker credit that
# came with it (agent Exp 5: dropping these claims cost 5 right answers). Every other failure
# (no citation, wrong span, unnamed voice, someone else's words) still drops the claim.
SALVAGE_CODES = {"V3"}
# Speaker values that mean "no credit": the evidence tags unnamed voices "[unknown]", and the
# model sometimes copies the tag instead of returning null (agent Exp 6: ai_factory_cost, V5).
NO_SPEAKER = {"", "unknown", "none", "null", "n/a"}


class Toolbox(Protocol):
    """What the agent may do. `DBToolbox` (below) implements it over Postgres; tests fake it."""

    def search(
        self, query: str, k: int, video_ids: list[str] | None, speaker: str | None
    ) -> list[Any]: ...

    def evidence(
        self, video_id: str, start: float, end: float, with_exchange: bool
    ) -> tuple[validator.Evidence, dict] | None:
        """(evidence over [start, end], info) where info has title, channel, people."""
        ...


@dataclass
class Block:
    """One numbered evidence passage shown to the model."""

    number: int
    evidence: validator.Evidence
    title: str
    channel: str
    people: dict[str, Any]  # name -> SpeakerRef
    exchange: ExchangeView | None = None


@dataclass
class Run:
    question: str
    video_ids: list[str] | None
    speaker: str | None
    started: float = field(default_factory=time.monotonic)
    plan: dict = field(default_factory=dict)
    tool_calls: int = 0
    blocks: list[Block] = field(default_factory=list)
    draft: dict = field(default_factory=dict)
    claims: list[validator.Claim] = field(default_factory=list)
    verdicts: list[validator.ClaimVerdict] = field(default_factory=list)
    validation_status: str = "skipped"
    issues: list[ValidationIssue] = field(default_factory=list)
    repaired: bool = False
    abstain: bool = False
    over_budget: bool = False
    response: AskResponse | None = None
    steps: list[dict] = field(default_factory=list)  # for the trace: one per node, with timing
    searches: list[dict] = field(default_factory=list)  # query, speaker, hits [video, start, end]


class State(TypedDict):
    run: Run


class Agent:
    def __init__(
        self,
        model: JSONModel,
        toolbox: Toolbox,
        validation: str | None = None,
        max_cost_usd: float | None = None,
        on_stage: Callable[[str], None] | None = None,
    ) -> None:
        settings = get_settings()
        self.model = model
        self.toolbox = toolbox
        self.validation = validation or settings.answer_validation
        self.max_cost = settings.answer_max_cost_usd if max_cost_usd is None else max_cost_usd
        self.on_stage = on_stage
        self.model_name = getattr(model, "model", "") or settings.answer_model
        self._usage0 = TokenUsage()
        self.last_trace: dict | None = None
        self.graph = self._build()

    # ------------------------------------------------------------------ helpers

    def _stage(self, name: str) -> None:
        if self.on_stage:
            self.on_stage(name)

    def _usage(self) -> TokenUsage:
        now = getattr(self.model, "usage", None) or TokenUsage()
        return TokenUsage(
            now.input_tokens - self._usage0.input_tokens,
            now.output_tokens - self._usage0.output_tokens,
        )

    def _cost(self) -> float:
        return cost_usd(self.model_name, self._usage()) or 0.0

    def _call(self, run: Run, system: str, user: str) -> dict:
        answer = self.model(system, user)
        if self._cost() > self.max_cost:
            run.over_budget = True
        return answer if isinstance(answer, dict) else {}

    # ------------------------------------------------------------------ nodes

    def plan(self, state: State) -> State:
        run = state["run"]
        self._stage("planning")
        filters = []
        if run.speaker:
            filters.append(f"The user restricted the answer to what {run.speaker} said.")
        run.plan = self._call(run, PLAN_SYSTEM, "\n".join([*filters, f"Question: {run.question}"]))
        return state

    def act(self, state: State) -> State:
        run = state["run"]
        self._stage("searching")
        searches = [s for s in run.plan.get("searches") or [] if isinstance(s, dict)]
        searches = [s for s in searches if str(s.get("query") or "").strip()][:MAX_SEARCHES]
        if not searches:
            searches = [{"query": run.question, "speaker": None}]
        ranked: list[Any] = []
        for s in searches:
            speaker = run.speaker or (s.get("speaker") or None)
            run.tool_calls += 1
            results = self.toolbox.search(str(s["query"]), SEARCH_K, run.video_ids, speaker)
            ranked.append(results)
            run.searches.append(
                {
                    "query": str(s["query"]),
                    "speaker": speaker,
                    "hits": [[h.video_id, round(h.start, 1), round(h.end, 1)] for h in results],
                }
            )
        hits = _interleave(ranked)[:READ_HITS]
        self._stage("reading")
        run.tool_calls += 1  # one read of the top hits' speaker-tagged lines
        exchanges_left = min(2, MAX_TOOL_CALLS - run.tool_calls)
        for i, hit in enumerate(hits):
            want_exchange = bool(run.plan.get("exchange")) and i < exchanges_left
            if want_exchange:
                run.tool_calls += 1
            found = self.toolbox.evidence(hit.video_id, hit.start, hit.end, want_exchange)
            if found is None:
                continue
            evidence, info = found
            run.blocks.append(
                Block(
                    number=len(run.blocks) + 1,
                    evidence=evidence,
                    title=info["title"],
                    channel=info["channel"],
                    people=info["people"],
                    exchange=info.get("exchange"),
                )
            )
        return state

    def draft(self, state: State) -> State:
        run = state["run"]
        self._stage("drafting")
        user = f"Question: {run.question}\n\n" + "\n\n".join(format_block(b) for b in run.blocks)
        run.draft = self._call(run, DRAFT_SYSTEM, user)
        self._claims_from(run)
        return state

    def validate(self, state: State) -> State:
        run = state["run"]
        self._stage("validating")
        run.verdicts, run.validation_status = [], "skipped"
        if self.validation == "off" or not run.claims:
            return state
        evidence = [b.evidence for b in run.blocks]
        try:
            run.verdicts = validator.validate(run.claims, evidence)
        except NotImplementedError:
            if self.validation == "on":
                raise
            return state  # auto: not implemented yet -> skipped
        failed = [v for v in run.verdicts if not v.ok]
        run.issues = [
            ValidationIssue(claim_id=v.claim_id, code=i.code, detail=i.detail)
            for v in failed
            for i in v.issues
        ]
        run.validation_status = "passed"
        return state

    def repair(self, state: State) -> State:
        run = state["run"]
        self._stage("drafting")
        run.repaired = True
        problems = "\n".join(
            f"- claim {i + 1}: " + "; ".join(f"{x.code} {x.detail}" for x in v.issues)
            for i, v in enumerate(run.verdicts)
            if not v.ok
        )
        user = (
            f"Question: {run.question}\n\n"
            + "\n\n".join(format_block(b) for b in run.blocks)
            + f"\n\nYour draft:\n{run.draft}\n\nProblems found:\n{problems}"
        )
        run.draft = self._call(run, REPAIR_SYSTEM, user)
        self._claims_from(run)
        return state

    def finalize(self, state: State) -> State:
        run = state["run"]
        if run.verdicts:  # the validator ran: drop (or salvage) the claims that still fail
            verdict = {v.claim_id: v for v in run.verdicts}
            kept: list[validator.Claim] = []
            salvaged: set[int] = set()
            for c in run.claims:
                v = verdict.get(c.id)
                if v is None or v.ok:
                    kept.append(c)
                elif _salvageable(c, v):
                    kept.append(_without_quotes(c))
                    salvaged.add(c.id)
            changed = len(kept) != len(run.claims) or salvaged
            run.claims = kept
            run.issues = [
                i.model_copy(update={"detail": f"{i.detail} (quote removed, claim kept)"})
                if i.claim_id in salvaged
                else i
                for i in run.issues
            ]
            if not run.claims:
                run.validation_status = "failed"
            elif run.repaired or changed:
                run.validation_status = "repaired"
        if not run.claims:
            return self.abstain(state)
        run.response = self._response(run, "answered")
        self._stage("done")
        return state

    def abstain(self, state: State) -> State:
        run = state["run"]
        run.claims = []
        run.response = self._response(run, "abstained")
        self._stage("done")
        return state

    # ------------------------------------------------------------------ routing

    def after_plan(self, state: State) -> str:
        return "abstain" if state["run"].over_budget else "act"

    def after_act(self, state: State) -> str:
        return "draft" if state["run"].blocks else "abstain"

    def after_draft(self, state: State) -> str:
        run = state["run"]
        if run.over_budget or run.draft.get("abstain") or not run.claims:
            return "abstain"
        return "validate"

    def after_validate(self, state: State) -> str:
        run = state["run"]
        failed = any(not v.ok for v in run.verdicts)
        if failed and not run.repaired and not run.over_budget:
            return "repair"
        return "finalize"

    def after_repair(self, state: State) -> str:
        run = state["run"]
        return "abstain" if run.over_budget or run.draft.get("abstain") else "validate"

    def _build(self):
        g = StateGraph(State)
        for name in ("plan", "act", "draft", "validate", "repair", "finalize", "abstain"):
            g.add_node(name, self._timed(name, getattr(self, name)))
        g.add_edge(START, "plan")
        g.add_conditional_edges("plan", self.after_plan, ["act", "abstain"])
        g.add_conditional_edges("act", self.after_act, ["draft", "abstain"])
        g.add_conditional_edges("draft", self.after_draft, ["validate", "abstain"])
        g.add_conditional_edges("validate", self.after_validate, ["repair", "finalize"])
        g.add_conditional_edges("repair", self.after_repair, ["validate", "abstain"])
        g.add_edge("finalize", END)
        g.add_edge("abstain", END)
        return g.compile()

    def _timed(self, name: str, node: Callable[[State], State]) -> Callable[[State], State]:
        """Run a node and add a trace step: its name, how long it took, what it decided."""

        def wrapped(state: State) -> State:
            started = time.monotonic()
            out = node(state)
            run = state["run"]
            step = {"step": name, "ms": int((time.monotonic() - started) * 1000)}
            step.update(_step_summary(name, run))
            run.steps.append(step)
            return out

        return wrapped

    def _trace(self, run: Run) -> dict:
        r = run.response
        assert r is not None
        return {
            "id": r.answer_id,
            "question": run.question,
            "video_ids": run.video_ids,
            "speaker": run.speaker,
            "status": r.status,
            "validation_status": r.validation.status,
            "model": r.usage.model,
            "prompt_version": PROMPT_VERSION,
            "input_tokens": r.usage.input_tokens,
            "output_tokens": r.usage.output_tokens,
            "cost_usd": r.usage.cost_usd,
            "latency_ms": r.usage.latency_ms,
            "plan": run.plan,
            "steps": run.steps,
            "citations": [
                [c.video_id, c.start, c.end, c.speaker.name if c.speaker else None]
                for c in r.citations
            ],
            "issues": [i.model_dump() for i in r.validation.issues],
        }

    # ------------------------------------------------------------------ public

    def ask(
        self,
        question: str,
        video_ids: list[str] | None = None,
        speaker: str | None = None,
        on_stage: Callable[[str], None] | None = None,
    ) -> AskResponse:
        if on_stage is not None:
            self.on_stage = on_stage
        self._usage0 = getattr(self.model, "usage", None) or TokenUsage()
        run = Run(question, video_ids, speaker)
        self.graph.invoke({"run": run})
        assert run.response is not None
        self.last_trace = self._trace(run)  # stored by the caller (raven.traces.write_trace)
        return run.response

    # ------------------------------------------------------------------ building the answer

    def _claims_from(self, run: Run) -> None:
        by_number = {b.number: b for b in run.blocks}
        claims: list[validator.Claim] = []
        for raw in (run.draft.get("claims") or [])[:MAX_CLAIMS]:
            if not isinstance(raw, dict) or not str(raw.get("text") or "").strip():
                continue
            citations = []
            for c in raw.get("citations") or []:
                block = by_number.get(c.get("evidence")) if isinstance(c, dict) else None
                if block is None:
                    continue
                try:
                    start, end = float(c["start"]), float(c["end"])
                except (KeyError, TypeError, ValueError):
                    continue
                if end < start:
                    start, end = end, start
                ev = block.evidence
                start, end = max(start, ev.start), min(max(end, start), ev.end)
                if end <= start:
                    start, end = ev.start, ev.end
                quote = c.get("quote")
                speaker = str(c.get("speaker") or "").strip()
                if speaker.lower() in NO_SPEAKER:  # the model copied the [unknown] tag
                    speaker = ""
                citations.append(
                    validator.Citation(
                        ev.video_id,
                        start,
                        end,
                        speaker or None,
                        str(quote).strip() if quote else None,
                    )
                )
            claims.append(validator.Claim(len(claims) + 1, str(raw["text"]).strip(), citations))
        run.claims = claims

    def _response(self, run: Run, status: str) -> AskResponse:
        usage = self._usage()
        cost = round(self._cost(), 6)
        claims_out: list[Claim] = []
        citations_out: list[CitationOut] = []
        seen: dict[tuple, int] = {}
        text_parts: list[str] = []
        for claim in run.claims:
            ids: list[int] = []
            for c in claim.citations:
                block = next((b for b in run.blocks if b.evidence.video_id == c.video_id), None)
                key = (c.video_id, round(c.start, 1), round(c.end, 1), c.speaker, c.quote)
                if key not in seen:
                    seen[key] = len(citations_out) + 1
                    citations_out.append(_citation_out(seen[key], c, run.blocks, block))
                ids.append(seen[key])
            claims_out.append(Claim(id=claim.id, text=claim.text, citation_ids=ids))
            marks = "".join(f"[{i}]" for i in dict.fromkeys(ids))
            text_parts.append(f"{claim.text} {marks}".strip())
        answered = status == "answered"
        return AskResponse(
            answer_id=uuid.uuid4().hex[:12],
            question=run.question,
            status="answered" if answered else "abstained",
            answer=" ".join(text_parts) if answered else ABSTAIN_TEXT,
            claims=claims_out if answered else [],
            citations=citations_out if answered else [],
            validation=Validation(
                status=run.validation_status,  # type: ignore[arg-type]
                issues=run.issues,
            ),
            usage=Usage(
                model=self.model_name,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cost_usd=cost,
                latency_ms=int((time.monotonic() - run.started) * 1000),
            ),
        )


# ---------------------------------------------------------------------- tracing


def _step_summary(name: str, run: Run) -> dict:
    """What a node decided, small enough to keep for every question."""
    if name == "plan":
        return {"plan": run.plan}
    if name == "act":
        return {
            "searches": run.searches,
            "read": [
                [b.evidence.video_id, round(b.evidence.start, 1), round(b.evidence.end, 1)]
                for b in run.blocks
            ],
            "tool_calls": run.tool_calls,
        }
    if name in ("draft", "repair"):
        return {
            "claims": len(run.draft.get("claims") or []),
            "abstain": bool(run.draft.get("abstain")),
        }
    if name == "validate":
        return {
            "verdicts": [
                [v.claim_id, v.ok, sorted({i.code for i in v.issues})] for v in run.verdicts
            ],
            "status": run.validation_status,
        }
    return {"over_budget": run.over_budget} if run.over_budget else {}


# ---------------------------------------------------------------------- formatting


def _interleave(lists: list[list[Any]]) -> list[Any]:
    """Round-robin over the search result lists, first occurrence of a (video, start) wins."""
    out, seen = [], set()
    for rank in range(max((len(x) for x in lists), default=0)):
        for hits in lists:
            if rank < len(hits):
                hit = hits[rank]
                key = (hit.video_id, round(hit.start))
                if key not in seen:
                    seen.add(key)
                    out.append(hit)
    return out


def format_block(block: Block) -> str:
    """One evidence passage: header, optional exchange line, speaker-tagged lines with times."""
    ev = block.evidence
    head = (
        f'[E{block.number}] "{block.title}" ({block.channel}), '
        f"{format_timestamp(ev.start)}-{format_timestamp(ev.end)} "
        f"(seconds {ev.start:.1f}-{ev.end:.1f})"
    )
    lines = [head]
    x = block.exchange
    if x is not None:
        asker = x.asker or "unknown"
        answerers = ", ".join(x.answerers) or "unknown"
        lines.append(
            f"Exchange ({x.kind}): question by {asker} at {x.question_start:.1f}-"
            f"{x.question_end:.1f} s; answered by {answerers}"
        )
    runs: list[list] = []  # [name, start, end, [texts]]
    for seg, name in zip(ev.segments, ev.speakers, strict=True):
        label = name or "unknown"
        if runs and runs[-1][0] == label:
            runs[-1][2] = seg.end
            runs[-1][3].append(seg.text.strip())
        else:
            runs.append([label, seg.start, seg.end, [seg.text.strip()]])
    lines += [f"[{n} {s:.1f}-{e:.1f}] {' '.join(t)}" for n, s, e, t in runs]
    return "\n".join(lines)


def _salvageable(claim: validator.Claim, verdict: validator.ClaimVerdict) -> bool:
    codes = {i.code for i in verdict.issues}
    return bool(codes) and codes <= SALVAGE_CODES and any(c.quote for c in claim.citations)


def _without_quotes(claim: validator.Claim) -> validator.Claim:
    """The claim with its quotes removed; a quoted citation also loses its speaker credit, since
    that credit was only checked against the quote (V4). The card then names whoever holds the
    cited lines, as for any uncredited citation."""
    return replace(
        claim,
        citations=[replace(c, quote=None, speaker=None) if c.quote else c for c in claim.citations],
    )


def _quote_owner(quote: str, segs: list) -> str | None:
    """The one named person whose lines hold an uncredited quote, else None (attribution
    principle 1: words are credited from the turn they sit in, not from the span's majority)."""
    held = validator.quote_holders(quote, [validator.normalize_text(s.text) for s, _ in segs])
    owners = {segs[i][1] for i in held} if held else set()
    return next(iter(owners)) if len(owners) == 1 else None


def _citation_out(cid: int, c: validator.Citation, blocks: list[Block], hint: Block | None):
    block = next(
        (
            b
            for b in blocks
            if b.evidence.video_id == c.video_id
            and b.evidence.start - 1 <= c.start
            and c.end <= b.evidence.end + 1
        ),
        hint,
    )
    ev = block.evidence if block else None
    people = block.people if block else {}
    segs = (
        [
            (s, n)
            for s, n in zip(ev.segments, ev.speakers, strict=True)
            if s.end > c.start and s.start < c.end
        ]
        if ev
        else []
    )
    ref = people.get(c.speaker) if c.speaker else None
    if ref is None and not c.speaker and c.quote:  # an uncredited quote: whoever said it
        owner = _quote_owner(c.quote, segs)
        ref = people.get(owner) if owner else None
    elif ref is None and not c.speaker:  # no credit given: show the person holding most of the span
        seconds: dict[str, float] = {}
        for s, n in segs:
            if n in people:
                seconds[n] = seconds.get(n, 0.0) + s.duration
        total = sum(s.duration for s, _ in segs) or 1.0
        if seconds:
            top = max(seconds, key=lambda k: seconds[k])
            ref = people[top] if seconds[top] / total > 0.6 else None
    excerpt_lines: list[str] = []
    for s, n in segs:
        label = n or "unknown"
        if excerpt_lines and excerpt_lines[-1][0] == label:
            excerpt_lines[-1][1].append(s.text.strip())
        else:
            excerpt_lines.append([label, [s.text.strip()]])
    return CitationOut(
        id=cid,
        video_id=c.video_id,
        video_title=block.title if block else "",
        channel=block.channel if block else "",
        start=c.start,
        end=c.end,
        url=youtube_timestamp_url(c.video_id, c.start),
        timestamp_label=format_timestamp(c.start),
        speaker=(
            Speaker(name=ref.name, attribution=ref.attribution, role=ref.role) if ref else None
        ),
        quote=c.quote,
        excerpt="\n".join(f"[{n}] {' '.join(t)}" for n, t in excerpt_lines),
    )


# ---------------------------------------------------------------------- Postgres toolbox


class DBToolbox:
    """The real tools over a SQLAlchemy session: `raven.retrieval.tools`, with each video's
    transcript and turns loaded once per toolbox."""

    def __init__(
        self, session, embed, teaser_index=None, method: str | None = None, reranker=None
    ) -> None:
        from raven.retrieval import tools

        self.tools = tools
        self.session = session
        self.embed = embed
        self.teaser_index = teaser_index
        self.method = method
        self.reranker = reranker
        self.pad = get_settings().evidence_pad_seconds
        self._ctx: dict[str, Any] = {}

    def _context(self, video_id: str):
        if video_id not in self._ctx:
            self._ctx[video_id] = self.tools.load_context(self.session, video_id)
        return self._ctx[video_id]

    def search(self, query, k, video_ids, speaker):
        return self.tools.search(
            self.session,
            query,
            self.embed,
            k=k,
            video_ids=video_ids,
            speaker=speaker,
            teaser_index=self.teaser_index,
            method=self.method,
            reranker=self.reranker,
        )

    def evidence(self, video_id, start, end, with_exchange):
        ctx = self._context(video_id)
        if ctx is None:
            return None
        exchange = self.tools.exchange_from(self.session, ctx, start) if with_exchange else None
        if exchange is not None:
            start = min(start, exchange.question_start)
        # read a little around the hit: an answer often starts just after the chunk ends
        last = ctx.segments[-1].end if ctx.segments else end
        start, end = max(0.0, start - self.pad), min(end + self.pad, max(last, end))
        views = self.tools.exchanges_in(self.session, ctx, start, end)
        info = {
            "title": ctx.video.title,
            "channel": ctx.video.channel.name,
            "people": ctx.people,
            "exchange": exchange,
        }
        return evidence_from_context(ctx, start, end, views), info
