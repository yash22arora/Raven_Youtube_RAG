"""Run the chunker benchmark: same questions, every chunker, scored with bench/metrics.py.

Flow per chunker: embed the chunks that have no vector yet, embed the questions, retrieve the
nearest `candidates` chunks of THAT chunker for each question (exact search), and score them
against the golden time ranges.
"""

from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from raven.bench import metrics
from raven.bench.metrics import QuestionScore, RankedChunk
from raven.bench.questions import BenchQuestion
from raven.ingest.types import embedding_text
from raven.models import TranscriptChunk, Video

Embed = Callable[[list[str]], list[list[float]]]
EMBED_BATCH = 256
METRIC_COLUMNS = (
    ("hit@k", "hit_at_k"),
    ("MRR", "mrr"),
    ("recall@k", "recall_at_k"),
    ("MAP@k", "map_at_k"),
    ("coverage@k", "coverage_at_k"),
    ("tokens@k", "tokens_at_k"),
    ("coverage@budget", "coverage_at_budget"),
)


class BenchmarkSetupError(RuntimeError):
    """The corpus can't answer the questions (missing video or chunker). Lists every problem."""


@dataclass
class QuestionResult:
    question_id: str
    question: str
    type: str
    first_relevant_rank: int | None
    relevant_total: int
    top_k: list[dict[str, Any]]
    scores: dict[str, float]


@dataclass
class BenchmarkResult:
    config: dict[str, Any]
    aggregates: dict[str, dict[str, float]] = field(default_factory=dict)
    by_type: dict[str, dict[str, dict[str, float]]] = field(default_factory=dict)
    questions: dict[str, list[QuestionResult]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _ranked(chunk: TranscriptChunk, video_id: str) -> RankedChunk:
    tokens = chunk.token_count if chunk.token_count is not None else len(chunk.text.split())
    return RankedChunk(
        chunk_id=chunk.id,
        video_id=video_id,
        start=chunk.start_seconds,
        end=chunk.end_seconds,
        tokens=tokens,
    )


def check_corpus(session: Session, questions: Sequence[BenchQuestion], chunkers: Sequence[str]):
    """Raise BenchmarkSetupError if a gold video or a chunker's chunks for it are missing."""
    gold_videos = sorted({g.video_id for q in questions for g in q.gold})
    known = set(
        session.scalars(
            select(Video.youtube_video_id).where(Video.youtube_video_id.in_(gold_videos))
        )
    )
    problems = [f"video {v!r} is not in the videos table" for v in gold_videos if v not in known]
    for chunker in chunkers:
        have = set(
            session.scalars(
                select(Video.youtube_video_id)
                .join(TranscriptChunk, TranscriptChunk.video_id == Video.id)
                .where(TranscriptChunk.chunker == chunker, Video.youtube_video_id.in_(gold_videos))
                .distinct()
            )
        )
        problems += [
            f"chunker {chunker!r} has no chunks for video {v!r} (run `raven ingest chunk`)"
            for v in gold_videos
            if v in known and v not in have
        ]
    if problems:
        raise BenchmarkSetupError("benchmark corpus is incomplete:\n  - " + "\n  - ".join(problems))


def embed_missing_chunks(
    session: Session, chunker: str, embed: Embed, batch_size: int = EMBED_BATCH
) -> int:
    """Embed this chunker's chunks that have no vector yet; commit per batch. Returns how many."""
    rows = session.execute(
        select(TranscriptChunk.id, TranscriptChunk.text, TranscriptChunk.context)
        .where(TranscriptChunk.chunker == chunker, TranscriptChunk.embedding.is_(None))
        .order_by(TranscriptChunk.id)
    ).all()
    for i in range(0, len(rows), batch_size):
        batch = rows[i : i + batch_size]
        vectors = embed([embedding_text(r) for r in batch])
        session.execute(
            update(TranscriptChunk),
            [{"id": r.id, "embedding": v} for r, v in zip(batch, vectors, strict=True)],
        )
        session.commit()
    return len(rows)


def retrieve(
    session: Session, chunker: str, query_vector: list[float], candidates: int
) -> list[RankedChunk]:
    """Nearest `candidates` chunks of one chunker across all videos, best first.

    The search is EXACT on purpose. With the HNSW index plus a WHERE on `chunker`, Postgres can
    silently return fewer rows than asked (the index scan filters after it picks its candidates),
    and the benchmark must measure chunking quality, not approximate-search error. The corpus is
    small, so a sequential scan is cheap.
    """
    session.execute(text("SET LOCAL enable_indexscan = off"))
    session.execute(text("SET LOCAL enable_bitmapscan = off"))
    rows = session.execute(
        select(TranscriptChunk, Video.youtube_video_id)
        .join(Video, Video.id == TranscriptChunk.video_id)
        .where(TranscriptChunk.chunker == chunker, TranscriptChunk.embedding.is_not(None))
        .order_by(TranscriptChunk.embedding.cosine_distance(query_vector), TranscriptChunk.id)
        .limit(candidates)
    ).all()
    return [_ranked(chunk, vid) for chunk, vid in rows]


def _pool(session: Session, chunker: str, video_ids: set[str]) -> list[RankedChunk]:
    rows = session.execute(
        select(TranscriptChunk, Video.youtube_video_id)
        .join(Video, Video.id == TranscriptChunk.video_id)
        .where(TranscriptChunk.chunker == chunker, Video.youtube_video_id.in_(video_ids))
        .order_by(TranscriptChunk.id)
    ).all()
    return [_ranked(chunk, vid) for chunk, vid in rows]


def _mean(rows: Sequence[dict[str, float]]) -> dict[str, float]:
    keys = ("hit_at_k", "recall_at_k", "coverage_at_budget")
    out = {k: sum(r[k] for r in rows) / len(rows) for k in keys}
    out["questions"] = len(rows)
    return out


def run_chunker_benchmark(
    session: Session,
    questions: Sequence[BenchQuestion],
    chunkers: Sequence[str],
    embed: Embed,
    k: int = 5,
    token_budget: int = 800,
    candidates: int = 50,
) -> BenchmarkResult:
    check_corpus(session, questions, chunkers)
    result = BenchmarkResult(
        config={
            "k": k,
            "token_budget": token_budget,
            "candidates": candidates,
            "min_overlap_seconds": metrics.MIN_OVERLAP_SECONDS,
            "embedding_model": getattr(embed, "model", None),
            "questions": len(questions),
            "chunkers": list(chunkers),
            "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
        }
    )
    # Questions are embedded once and reused for every chunker.
    query_vectors = embed([q.question for q in questions]) if questions else []
    session.commit()  # keep question vectors in the embedding cache even if nothing else commits
    for chunker in chunkers:
        embed_missing_chunks(session, chunker, embed)
        per_question: list[QuestionResult] = []
        scores: list[QuestionScore] = []
        for q, qv in zip(questions, query_vectors, strict=True):
            ranked = retrieve(session, chunker, qv, candidates)
            pool = _pool(session, chunker, {g.video_id for g in q.gold})
            try:
                score = metrics.score_question(ranked, pool, q.gold, k, token_budget)
            except ValueError as exc:
                raise BenchmarkSetupError(f"question {q.id} / {chunker}: {exc}") from exc
            scores.append(score)
            flags = [metrics.is_relevant(c, q.gold) for c in ranked]
            first = next((i + 1 for i, rel in enumerate(flags) if rel), None)
            per_question.append(
                QuestionResult(
                    question_id=q.id,
                    question=q.question,
                    type=q.type,
                    first_relevant_rank=first,
                    relevant_total=score.relevant_total,
                    top_k=[
                        {
                            "chunk_id": c.chunk_id,
                            "video_id": c.video_id,
                            "start": c.start,
                            "end": c.end,
                            "relevant": rel,
                        }
                        for c, rel in zip(ranked[:k], flags[:k], strict=False)
                    ],
                    scores=asdict(score),
                )
            )
        result.aggregates[chunker] = metrics.aggregate(scores)
        result.questions[chunker] = per_question
        grouped: dict[str, list[dict[str, float]]] = defaultdict(list)
        for qr in per_question:
            grouped[qr.type].append(qr.scores)
        result.by_type[chunker] = {t: _mean(rows) for t, rows in sorted(grouped.items())}
    return result


def _f(x: float) -> str:
    return f"{x:.3f}"


def main_table(result: BenchmarkResult) -> str:
    headers = [h for h, _ in METRIC_COLUMNS] + ["chunks/answer"]
    lines = ["| chunker | " + " | ".join(headers) + " |", "|" + "---|" * (len(headers) + 1)]
    for chunker, agg in result.aggregates.items():
        cells = [_f(agg.get(key, 0.0)) for _, key in METRIC_COLUMNS]
        cells.append(_f(agg.get("relevant_total", 0.0)))
        lines.append(f"| {chunker} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def render_markdown(result: BenchmarkResult) -> str:
    cfg = result.config
    out = ["# Chunker benchmark", ""]
    out += [f"- {key}: {value}" for key, value in cfg.items()]
    out += ["", "## Results", "", main_table(result), ""]
    out += [
        "- hit@k and MRR are best-case: one relevant chunk in the top k is enough.",
        "- recall@k and MAP@k count every relevant chunk, so a chunker that splits an answer "
        "into many pieces is not flattered.",
        "- coverage@budget gives each chunker the same number of tokens, so it is the fair "
        "cross-chunker comparison.",
        "",
        "## By question type (hit@k / recall@k / coverage@budget)",
        "",
        "| chunker | type | questions | hit@k | recall@k | coverage@budget |",
        "|---|---|---|---|---|---|",
    ]
    for chunker, types in result.by_type.items():
        for t, m in types.items():
            out.append(
                f"| {chunker} | {t} | {int(m['questions'])} | {_f(m['hit_at_k'])} | "
                f"{_f(m['recall_at_k'])} | {_f(m['coverage_at_budget'])} |"
            )
    out += ["", "## Misses (hit@k = 0)", ""]
    for chunker, qrs in result.questions.items():
        missed = [qr for qr in qrs if qr.scores["hit_at_k"] == 0]
        out.append(f"### {chunker}")
        out += [f"- {qr.question_id}: {qr.question}" for qr in missed] or ["- none"]
        out.append("")
    return "\n".join(out)


def write_report(result: BenchmarkResult, out_dir: str | Path) -> tuple[Path, Path]:
    import json

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    md_path = out / f"{stamp}_chunkers.md"
    json_path = out / f"{stamp}_chunkers.json"
    md_path.write_text(render_markdown(result), encoding="utf-8")
    json_path.write_text(json.dumps(result.to_dict(), indent=2, ensure_ascii=False), "utf-8")
    return md_path, json_path
