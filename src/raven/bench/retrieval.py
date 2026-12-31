"""`bench retrieval`: BM25, dense and their combinations, on the golden questions.

Every question searches ALL videos through each video's preferred chunks (turns_v2 where
diarized, else pause_v1), like the real search will. The two candidate lists (50 each) are
fetched once per question and every method combines them in memory, so the methods are compared
on identical candidates. Scoring is the same as the chunker benchmark (hit@k, MRR, recall@k,
coverage@budget against golden time ranges), plus a paired bootstrap against `dense`.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from raven.bench import metrics
from raven.bench.metrics import RankedChunk
from raven.bench.questions import BenchQuestion
from raven.bench.runner import embed_missing_chunks
from raven.bench.stats import paired_bootstrap
from raven.ingest.chunking.preferred import (
    DIARIZED_CHUNKER,
    FALLBACK_CHUNKER,
    preferred_chunks_query,
)
from raven.models import TranscriptChunk, Video
from raven.retrieval import legs
from raven.retrieval.dedupe import DEFAULT_THRESHOLD
from raven.retrieval.search import (
    CANDIDATES,
    RERANK_POOL,
    TeaserIndex,
    combine,
    parse_method,
)
from raven.retrieval.types import Hit

Embed = Callable[[list[str]], list[list[float]]]
DEFAULT_METHODS = (
    "dense",
    "bm25",
    "rrf",
    "wrrf:0.3",
    "wrrf:0.5",
    "split:1",
    "split:2",
)
KEYS = ("hit_at_k", "mrr", "recall_at_k", "coverage_at_budget")
BASELINE = "dense"


def _ranked(hit: Hit) -> RankedChunk:
    return RankedChunk(hit.chunk_id, hit.video_id, hit.start, hit.end, hit.tokens)


def _first_rank(hits: Sequence[Hit], gold) -> int | None:
    for i, h in enumerate(hits, start=1):
        if metrics.is_relevant(_ranked(h), gold):
            return i
    return None


@dataclass
class QuestionRow:
    set: str
    question_id: str
    question: str
    ranks: dict[str, int | None]  # method -> first relevant rank within the final top k (or None)
    scores: dict[str, dict[str, float]]  # method -> metric -> value
    bm25_rank: int | None  # first relevant rank in the raw BM25 candidates
    dense_rank: int | None


@dataclass
class RetrievalResult:
    config: dict
    methods: list[str]
    rows: list[QuestionRow] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "config": self.config,
            "methods": self.methods,
            "rows": [asdict(r) for r in self.rows],
        }


def _pool(session: Session, video_ids: set[str]) -> dict[str, list[RankedChunk]]:
    query = preferred_chunks_query().join(Video, Video.id == TranscriptChunk.video_id)
    query = query.add_columns(Video.youtube_video_id).where(Video.youtube_video_id.in_(video_ids))
    pool: dict[str, list[RankedChunk]] = {}
    for chunk, youtube_id in session.execute(query):
        pool.setdefault(youtube_id, []).append(
            RankedChunk(
                chunk.id, youtube_id, chunk.start_seconds, chunk.end_seconds, chunk.token_count or 0
            )
        )
    return pool


def run_retrieval_benchmark(
    session: Session,
    sets: dict[str, Sequence[BenchQuestion]],
    methods: Sequence[str],
    embed: Embed,
    k: int = 5,
    token_budget: int = 800,
    candidates: int = CANDIDATES,
    dedupe_threshold: float = DEFAULT_THRESHOLD,
    reranker: Callable[[str, Sequence[Hit]], list[Hit]] | None = None,
) -> RetrievalResult:
    parsed = [parse_method(m) for m in methods]
    names = [m.spec for m in parsed]
    teaser_index = (
        TeaserIndex.build(session, dedupe_threshold) if any(m.dedupe for m in parsed) else None
    )
    for chunker in (DIARIZED_CHUNKER, FALLBACK_CHUNKER):  # chunks added since the last embedding
        embed_missing_chunks(session, chunker, embed)
    all_q = [(name, q) for name, qs in sets.items() for q in qs]
    vectors = embed([q.question for _, q in all_q])
    session.commit()  # keep the question vectors in the embedding cache
    pools = _pool(session, {g.video_id for _, q in all_q for g in q.gold})
    result = RetrievalResult(
        config={
            "k": k,
            "token_budget": token_budget,
            "candidates": candidates,
            "dedupe_threshold": dedupe_threshold,
            "embedding_model": getattr(embed, "model", None),
            "questions": {name: len(qs) for name, qs in sets.items()},
            "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
        },
        methods=names,
    )
    for (set_name, q), qv in zip(all_q, vectors, strict=True):
        bm25_hits = legs.bm25(session, q.question, candidates)
        dense_hits = legs.dense(session, qv, candidates)
        pool = [c for g in {g.video_id for g in q.gold} for c in pools.get(g, [])]
        row = QuestionRow(
            set_name, q.id, q.question, {}, {}, _first_rank(bm25_hits, q.gold),
            _first_rank(dense_hits, q.gold),
        )  # fmt: skip
        for method in parsed:
            if method.rerank:
                if reranker is None:
                    raise ValueError(f"{method.spec} needs a reranker")
                pool_hits = combine(method, bm25_hits, dense_hits, RERANK_POOL, teaser_index)
                top = reranker(q.question, pool_hits)
            else:
                top = combine(method, bm25_hits, dense_hits, candidates, teaser_index)
            try:
                score = metrics.score_question(
                    [_ranked(h) for h in top], pool, q.gold, k, token_budget
                )
            except ValueError as exc:
                raise ValueError(f"question {q.id}: {exc}") from exc
            row.ranks[method.spec] = _first_rank(top[:k], q.gold)
            row.scores[method.spec] = {key: float(getattr(score, key)) for key in KEYS}
        result.rows.append(row)
    return result


def _f(x: float) -> str:
    return f"{x:.3f}"


def _mean(rows: Sequence[QuestionRow], method: str, key: str) -> float:
    return sum(r.scores[method][key] for r in rows) / len(rows) if rows else 0.0


def _table(result: RetrievalResult, rows: Sequence[QuestionRow]) -> list[str]:
    out = [
        "| method | hit@k | MRR | recall@k | coverage@budget | MRR vs dense (95% CI) | "
        "hit@k vs dense (95% CI) |",
        "|---|---|---|---|---|---|---|",
    ]
    base = {key: [r.scores[BASELINE][key] for r in rows] for key in KEYS}
    for m in result.methods:
        cells = [_f(_mean(rows, m, key)) for key in KEYS]
        if m == BASELINE or not rows:
            cis = ["-", "-"]
        else:
            cis = []
            for key in ("mrr", "hit_at_k"):
                mean, lo, hi = paired_bootstrap([r.scores[m][key] for r in rows], base[key])
                cis.append(f"{mean:+.3f} [{lo:+.3f}, {hi:+.3f}]")
        out.append(f"| {m} | " + " | ".join(cells) + f" | {cis[0]} | {cis[1]} |")
    return out


def render_markdown(result: RetrievalResult) -> str:
    out = ["# Retrieval benchmark", ""]
    out += [f"- {key}: {value}" for key, value in result.config.items()]
    names = sorted({r.set for r in result.rows})
    sections = [("all questions", result.rows)] + [
        (n, [r for r in result.rows if r.set == n]) for n in names if len(names) > 1
    ]
    for title, rows in sections:
        out += ["", f"## {title} ({len(rows)} questions)", ""]
        out += _table(result, rows)
    out += ["", "## Questions that flip against dense (hit@k differs)", ""]
    for m in result.methods:
        if m == BASELINE:
            continue
        flips = [r for r in result.rows if (r.ranks[m] is None) != (r.ranks[BASELINE] is None)]
        out += [f"### {m}", ""]
        if not flips:
            out += ["none", ""]
            continue
        out += [
            "| question | dense | bm25 (raw) | dense (raw) | " + m + " |",
            "|---|---|---|---|---|",
        ]
        for r in flips:
            cells = [r.ranks[BASELINE], r.bm25_rank, r.dense_rank, r.ranks[m]]
            out.append(
                f"| {r.question_id} | "
                + " | ".join("-" if c is None else str(c) for c in cells)
                + " |"
            )
        out.append("")
    return "\n".join(out)


def write_report(result: RetrievalResult, out_dir: str | Path, tag: str = "retrieval") -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = out / f"{stamp}_{tag}.md"
    path.write_text(render_markdown(result), encoding="utf-8")
    (out / f"{stamp}_{tag}.json").write_text(
        json.dumps(result.to_dict(), indent=2, ensure_ascii=False), "utf-8"
    )
    return path
