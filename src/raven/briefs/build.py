"""Build an episode's brief: cited summary points and suggested questions (built at ingestion).

Flow for one video (B1-B6; the tests check each one):

  B1. Sections: chapters, else ~8-minute windows, at chunk boundaries (`sections.py`). Teaser
      lines (the cold-open montage) are left out; the moments the teaser highlights are pointed
      out to the model as the channel's own picks.
  B2. Per section, one model call returns 0-3 points (each with citations, like an answer's
      claims) and 0-2 questions that section answers. Stray caption punctuation is removed from a
      quote (`tidy_quote`); a quote over MAX_QUOTE_WORDS is then cut to its
      leading whole sentences that fit (still verbatim: a contiguous stretch of a verbatim
      quote); if even its first sentence is too long, the quote is dropped and the point keeps
      its citation.
  B3. Every point goes through the citation validator (`answers.validate`, V1-V6) against that
      section's lines. Failing points are dropped, except a point failing only V3 (inexact
      quote), which keeps its citation without the quote (the agent's salvage rule, agent Exp 6).
      There is no repair call: a brief has plenty of candidates to choose from.
  B4. One last call picks the `brief_points` best points and `brief_questions` best questions by
      id, and writes a one-sentence headline. Unknown ids are ignored; if the call returns
      nothing usable, the first candidates in time order are kept.
  B5. Each picked question is asked once through the real agent, restricted to this video. A
      question the agent abstains on is dropped, so a suggestion never leads to "not discussed",
      and tapping one later is answered from the LLM cache.
  Section calls and pre-answers run `brief_parallel` at a time (6): a first build went from
      2 min 20 s one after another. The answerer must then be thread-safe (`thread_safe_answerer`).
  B6. A cost guard stops the section calls past `brief_max_cost_usd` (the brief is then built
      from the sections read so far).

Points are stored with their citations already rendered for the API (`api.schemas.Citation`),
through the same rules as an answer's citations, so a card shows the same speaker credit.
"""

import hashlib
import re
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from raven.answers import validate as validator
from raven.answers.agent import (
    NO_SPEAKER,
    Block,
    _citation_out,
    _salvageable,
    _without_quotes,
    format_block,
)
from raven.answers.evidence import evidence_from_context
from raven.briefs.prompts import BRIEF_PROMPT_VERSION, PICK_SYSTEM, SECTION_SYSTEM
from raven.briefs.sections import Section, drop_ranges, make_sections
from raven.citations import format_timestamp
from raven.config import get_settings
from raven.ingest.chunking.preferred import preferred_chunks_query
from raven.llm import JSONModel, Usage, cost_usd
from raven.models import EpisodeBrief, TranscriptChunk, Video
from raven.retrieval import dedupe, legs, tools
from raven.retrieval.tools import VideoContext
from raven.retrieval.types import Hit

MIN_SECTION_WORDS = 40  # a section with less speech than this (after the teaser cut) is skipped
MAX_POINTS_PER_SECTION = 3
MAX_QUESTIONS_PER_SECTION = 2
MAX_QUOTE_WORDS = 30  # a longer quote is a wall of caption text on a card (first 3 real briefs had
# 60-70-word "quotes"; dropping them left brief Exp 2 with almost none, so they are now trimmed)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_STRAY_PUNCT = re.compile(r"(^|[\s.,;:!?])\s*[.,;:]+(?=\s)")  # ", . two" in auto captions

Answerer = Callable[[str, list[str]], Any]  # (question, video_ids) -> AskResponse


def tidy_quote(quote: str) -> str:
    """Drop punctuation-only tokens that auto captions leave behind ("kids, . two" -> "kids,
    two"). Words are untouched, and the validator ignores punctuation, so the quote stays
    verbatim."""
    return " ".join(_STRAY_PUNCT.sub(r"\1", quote).split())


def trim_quote(quote: str, max_words: int = MAX_QUOTE_WORDS) -> str | None:
    """The leading whole sentences of `quote` that fit in `max_words`; None if even the first
    sentence is longer. Captions often have no punctuation: then the quote is one "sentence"
    and is kept only if it already fits."""
    if len(quote.split()) <= max_words:
        return quote
    kept: list[str] = []
    words = 0
    for sentence in _SENTENCE_END.split(quote):
        n = len(sentence.split())
        if words + n > max_words:
            break
        kept.append(sentence)
        words += n
    return " ".join(kept) or None


@dataclass
class Candidate:
    id: str  # "P3" / "Q2"
    start: float
    text: str
    section: Section
    claim: validator.Claim | None = None  # points only
    block: Block | None = None  # points only: the section's evidence, for rendering
    end: float = 0.0  # questions only: where the answer is


@dataclass
class BriefResult:
    headline: str | None
    points: list[dict]
    questions: list[dict]
    inputs_hash: str
    cost_usd: float
    stats: dict = field(default_factory=dict)


def inputs_hash(ctx: VideoContext, model: str) -> str:
    """What a brief depends on: the prompts, the model, and every line with its credited name."""
    h = hashlib.sha256(f"{BRIEF_PROMPT_VERSION}|{model}".encode())
    for seg, name in zip(ctx.segments, ctx.labels(), strict=True):
        h.update(f"|{seg.start:.2f}|{name or ''}|{seg.text}".encode())
    return h.hexdigest()


def teaser_ranges(chunks: Sequence[Hit]) -> tuple[list[tuple], list[tuple]]:
    """(teaser chunk ranges, ranges of the later chunks they were cut from)."""
    found = dedupe.find_teasers(chunks)
    by_id = {c.chunk_id: c for c in chunks}
    teasers = [(by_id[t].start, by_id[t].end) for t in found]
    originals = sorted({(by_id[o].start, by_id[o].end) for os_ in found.values() for o in os_})
    return teasers, originals


class BriefBuilder:
    def __init__(
        self,
        model: JSONModel,
        answerer: Answerer | None = None,
        points: int | None = None,
        questions: int | None = None,
        max_cost_usd: float | None = None,
        parallel: int | None = None,
    ) -> None:
        settings = get_settings()
        self.parallel = max(1, parallel if parallel is not None else settings.brief_parallel)
        self.model = model
        self.model_name = getattr(model, "model", "") or settings.brief_model
        self.answerer = answerer
        self.n_points = points if points is not None else settings.brief_points
        self.n_questions = questions if questions is not None else settings.brief_questions
        self.max_cost = max_cost_usd if max_cost_usd is not None else settings.brief_max_cost_usd
        self._usage0 = Usage()

    # ------------------------------------------------------------------ cost

    def _cost(self) -> float:
        now = getattr(self.model, "usage", None) or Usage()
        used = Usage(
            now.input_tokens - self._usage0.input_tokens,
            now.output_tokens - self._usage0.output_tokens,
        )
        return cost_usd(self.model_name, used) or 0.0

    # ------------------------------------------------------------------ build

    def build(self, ctx: VideoContext, chunks: Sequence[Hit]) -> BriefResult | None:
        if not ctx.segments:
            return None
        self._usage0 = getattr(self.model, "usage", None) or Usage()
        stats: dict[str, Any] = {
            "sections": 0,
            "sections_read": 0,
            "points_drafted": 0,
            "points_valid": 0,
            "points_salvaged": 0,
            "questions_drafted": 0,
            "questions_answered": 0,
            "stopped_early": False,
        }
        teasers, highlights = teaser_ranges(chunks)
        stats["teaser_seconds"] = round(sum(b - a for a, b in teasers), 1)
        sections = make_sections(
            ctx.segments[0].start,
            ctx.segments[-1].end,
            ctx.video.chapters,
            [c.start for c in chunks],
        )
        stats["sections"] = len(sections)
        points: list[Candidate] = []
        questions: list[Candidate] = []
        for section, block, raw in self._read_sections(ctx, sections, teasers, highlights, stats):
            raw = raw if isinstance(raw, dict) else {}
            drafted = self._points(raw, block)
            stats["points_drafted"] += len(drafted)
            for claim in self._validated(drafted, block, stats):
                points.append(
                    Candidate(
                        f"P{len(points) + 1}",
                        min(c.start for c in claim.citations),
                        claim.text,
                        section,
                        claim=claim,
                        block=block,
                    )
                )
            for q in self._questions(raw, block):
                stats["questions_drafted"] += 1
                questions.append(Candidate(f"Q{len(questions) + 1}", q[1], q[0], section, end=q[2]))
        headline, chosen_points, chosen_questions = self._pick(ctx, points, questions)  # B4
        kept_questions = self._preanswer(ctx, chosen_questions, stats)  # B5
        cost = self._cost() + stats.get("preanswer_cost_usd", 0.0)
        return BriefResult(
            headline=headline,
            points=[self._point_out(p) for p in chosen_points],
            questions=[
                {"question": q.text, "start": round(q.start, 2), "end": round(q.end, 2)}
                for q in kept_questions
            ],
            inputs_hash=inputs_hash(ctx, self.model_name),
            cost_usd=round(cost, 6),
            stats=stats,
        )

    # ------------------------------------------------------------------ sections

    def _read_sections(
        self,
        ctx: VideoContext,
        sections: list[Section],
        teasers: list[tuple[float, float]],
        highlights: list[tuple[float, float]],
        stats: dict,
    ) -> list[tuple[Section, Any, Any]]:
        """B1-B3 + B6: one section call per section, `parallel` at a time, in waves; the cost
        guard is checked before each wave. Results come back in section order, so the points'
        ids and the brief don't depend on which call finished first."""
        todo = [
            (section, block)
            for section in sections
            if (block := self._section_block(ctx, section, teasers)) is not None
        ]
        done: list[tuple[Section, Any, Any]] = []
        with ThreadPoolExecutor(max_workers=self.parallel) as pool:
            for i in range(0, len(todo), self.parallel):
                if self._cost() > self.max_cost:
                    stats["stopped_early"] = True
                    break
                wave = todo[i : i + self.parallel]
                prompts = [self._section_prompt(ctx, s, b, highlights) for s, b in wave]
                answers = list(pool.map(lambda p: self.model(SECTION_SYSTEM, p), prompts))
                done += [(s, b, raw) for (s, b), raw in zip(wave, answers, strict=True)]
        stats["sections_read"] = len(done)
        return done

    def _section_block(
        self, ctx: VideoContext, section: Section, teasers: Sequence[tuple]
    ) -> Block | None:
        ev = evidence_from_context(ctx, section.start, section.end)
        pairs = drop_ranges(
            list(zip(ev.segments, ev.speakers, strict=True)),
            teasers,
            start=lambda p: p[0].start,
            end=lambda p: p[0].end,
        )
        if sum(len(s.text.split()) for s, _ in pairs) < MIN_SECTION_WORDS:
            return None
        ev = validator.Evidence(
            video_id=ev.video_id,
            start=pairs[0][0].start,
            end=pairs[-1][0].end,
            segments=[s for s, _ in pairs],
            speakers=[n for _, n in pairs],
            attribution=ev.attribution,
            exchanges=[],
        )
        return Block(1, ev, ctx.video.title, ctx.video.channel.name, ctx.people)

    @staticmethod
    def _section_prompt(
        ctx: VideoContext, section: Section, block: Block, highlights: Sequence[tuple]
    ) -> str:
        lines = [f'Episode: "{ctx.video.title}" ({ctx.video.channel.name})']
        span = f"{format_timestamp(section.start)}-{format_timestamp(section.end)}"
        lines.append(f"Section: {section.title or 'untitled'} ({span})")
        picked = [(a, b) for a, b in highlights if b > section.start and a < section.end]
        if picked:
            moments = ", ".join(f"{a:.0f}-{b:.0f} s" for a, b in picked)
            lines.append(f"The channel's own teaser highlights these moments: {moments}")
        return "\n".join([*lines, "", format_block(block)])

    @staticmethod
    def _points(raw: dict, block: Block) -> list[validator.Claim]:
        ev = block.evidence
        claims: list[validator.Claim] = []
        for p in (raw.get("points") or [])[:MAX_POINTS_PER_SECTION]:
            if not isinstance(p, dict) or not str(p.get("text") or "").strip():
                continue
            citations = []
            for c in p.get("citations") or []:
                if not isinstance(c, dict):
                    continue
                try:
                    start, end = float(c["start"]), float(c["end"])
                except (KeyError, TypeError, ValueError):
                    continue
                if end < start:
                    start, end = end, start
                start, end = max(start, ev.start), min(max(end, start), ev.end)
                if end <= start:
                    continue
                speaker = str(c.get("speaker") or "").strip()
                if speaker.lower() in NO_SPEAKER:
                    speaker = ""
                quote = str(c.get("quote") or "").strip() or None
                if quote:
                    quote = trim_quote(tidy_quote(quote))
                citations.append(
                    validator.Citation(ev.video_id, start, end, speaker or None, quote)
                )
            claims.append(validator.Claim(len(claims) + 1, str(p["text"]).strip(), citations))
        return claims

    @staticmethod
    def _validated(
        claims: list[validator.Claim], block: Block, stats: dict
    ) -> list[validator.Claim]:
        if not claims:
            return []
        verdicts = {v.claim_id: v for v in validator.validate(claims, [block.evidence])}
        kept = []
        for c in claims:
            v = verdicts.get(c.id)
            if v is not None and v.ok:
                kept.append(c)
                stats["points_valid"] += 1
            elif v is not None and _salvageable(c, v):
                kept.append(_without_quotes(c))
                stats["points_salvaged"] += 1
        return kept

    @staticmethod
    def _questions(raw: dict, block: Block) -> list[tuple[str, float, float]]:
        ev = block.evidence
        out = []
        for q in (raw.get("questions") or [])[:MAX_QUESTIONS_PER_SECTION]:
            if not isinstance(q, dict) or not str(q.get("question") or "").strip():
                continue
            try:
                start, end = float(q["start"]), float(q["end"])
            except (KeyError, TypeError, ValueError):
                start, end = ev.start, ev.end
            start, end = max(min(start, end), ev.start), min(max(start, end), ev.end)
            if end <= start:
                start, end = ev.start, ev.end
            out.append((str(q["question"]).strip(), start, end))
        return out

    # ------------------------------------------------------------------ pick + pre-answer

    def _pick(
        self, ctx: VideoContext, points: list[Candidate], questions: list[Candidate]
    ) -> tuple[str | None, list[Candidate], list[Candidate]]:
        if not points and not questions:
            return None, [], []
        listing = [f'Episode: "{ctx.video.title}" ({ctx.video.channel.name})', "", "Points:"]
        listing += [f"{p.id} [{format_timestamp(p.start)}] {p.text}" for p in points]
        listing += ["", "Questions:"]
        listing += [f"{q.id} [{format_timestamp(q.start)}] {q.text}" for q in questions]
        system = PICK_SYSTEM.replace("{points}", str(self.n_points)).replace(
            "{questions}", str(self.n_questions)
        )
        raw = self.model(system, "\n".join(listing))
        raw = raw if isinstance(raw, dict) else {}
        by_id = {c.id: c for c in [*points, *questions]}

        def chosen(key: str, pool: list[Candidate], n: int) -> list[Candidate]:
            allowed = {c.id for c in pool}
            ids = [str(i).strip() for i in raw.get(key) or [] if isinstance(i, (str, int))]
            ids = [i for i in dict.fromkeys(ids) if i in allowed]
            picked = [by_id[i] for i in ids][:n] or pool[:n]  # B4 fallback
            return sorted(picked, key=lambda c: c.start)

        headline = str(raw.get("headline") or "").strip() or None
        return (
            headline,
            chosen("points", points, self.n_points),
            chosen("questions", questions, self.n_questions),
        )

    def _preanswer(
        self, ctx: VideoContext, questions: list[Candidate], stats: dict
    ) -> list[Candidate]:
        if self.answerer is None:
            stats["preanswered"] = False
            return questions
        stats["preanswered"] = True
        kept, cost = [], 0.0
        answerer = self.answerer
        with ThreadPoolExecutor(max_workers=self.parallel) as pool:  # the answerer must be
            responses = list(pool.map(lambda q: answerer(q.text, [ctx.youtube_id]), questions))
        for q, response in zip(questions, responses, strict=True):  # thread-safe if parallel > 1
            cost += float(getattr(getattr(response, "usage", None), "cost_usd", 0.0) or 0.0)
            if getattr(response, "status", "") == "answered" and response.citations:
                kept.append(q)
        stats["questions_answered"] = len(kept)
        stats["preanswer_cost_usd"] = round(cost, 6)
        return kept

    @staticmethod
    def _point_out(p: Candidate) -> dict:
        assert p.claim is not None and p.block is not None
        citations = [
            _citation_out(i + 1, c, [p.block], p.block).model_dump()
            for i, c in enumerate(p.claim.citations)
        ]
        return {"text": p.text, "citations": citations}


# ---------------------------------------------------------------------- database


def thread_safe_answerer(
    sessions: Callable[[], Any], commit: bool = True
) -> Callable[[str, list[str]], Any]:
    """An answerer for `_preanswer` that runs each question through its own agent and session, so
    several can run at once (an agent's session must not be shared between threads)."""

    def answer(question: str, video_ids: list[str]) -> Any:
        from raven.answers.factory import build_agent

        with sessions() as session:
            agent, _, _ = build_agent(session)
            response = agent.ask(question, video_ids=video_ids)
            if commit:
                session.commit()  # keep the LLM and embedding caches
            return response

    return answer


def load_inputs(session: Session, video: Video) -> tuple[VideoContext | None, list[Hit]]:
    ctx = tools.load_context(session, video.youtube_video_id)
    rows = session.scalars(
        preferred_chunks_query()
        .where(TranscriptChunk.video_id == video.id)
        .order_by(TranscriptChunk.start_seconds)
    )
    return ctx, [legs._hit(c, video.youtube_video_id, 0.0, 0) for c in rows]


def brief_state(session: Session, video: Video, model_name: str) -> str:
    """'missing', 'fresh' or 'stale' (built from other lines, names, prompts or model)."""
    row = session.get(EpisodeBrief, video.id)
    if row is None:
        return "missing"
    ctx = tools.load_context(session, video.youtube_video_id)
    if ctx is None or row.inputs_hash != inputs_hash(ctx, model_name):
        return "stale"
    return "fresh"


def build_and_store(
    session: Session, video: Video, builder: BriefBuilder, redo: bool = False
) -> tuple[str, EpisodeBrief | None]:
    """('built' | 'fresh' | 'empty', row). A fresh brief is kept unless `redo`."""
    ctx, chunks = load_inputs(session, video)
    if ctx is None or not ctx.segments:
        return "empty", None
    row = session.get(EpisodeBrief, video.id)
    if row is not None and not redo and row.inputs_hash == inputs_hash(ctx, builder.model_name):
        return "fresh", row
    result = builder.build(ctx, chunks)
    if result is None:
        return "empty", None
    if row is None:
        row = EpisodeBrief(video_id=video.id)
        session.add(row)
    row.headline = result.headline
    row.points = result.points
    row.questions = result.questions
    row.prompt_version = BRIEF_PROMPT_VERSION
    row.model = builder.model_name
    row.inputs_hash = result.inputs_hash
    row.stats = result.stats
    row.cost_usd = result.cost_usd
    session.flush()
    return "built", row


def videos_needing_briefs(session: Session, model_name: str) -> list[Video]:
    """Videos with a transcript whose brief is missing or stale, oldest first."""
    videos = session.scalars(
        select(Video).where(Video.transcript_status == "fetched").order_by(Video.published_at)
    )
    return [v for v in videos if brief_state(session, v, model_name) != "fresh"]
