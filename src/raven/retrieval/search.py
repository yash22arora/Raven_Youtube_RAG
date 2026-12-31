"""Retrieval methods: which legs to run, how to combine them, optional teaser dedupe.

A method is written as a string (used by `raven bench retrieval` and by the `retrieval_method`
setting): `dense`, `bm25`, `rrf`, `wrrf:<w>` (BM25 weight w, dense weight 1), `split:<n>` (n
BM25 hits then dense), each optionally followed by `+dedupe` and / or `+rerank`.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from raven.ingest.chunking.preferred import preferred_chunks_query
from raven.models import TranscriptChunk, Video
from raven.retrieval import dedupe as dedupe_mod
from raven.retrieval import legs
from raven.retrieval.fusion import fixed_split, rrf, weighted_rrf
from raven.retrieval.types import Hit

CANDIDATES = 50
RERANK_POOL = 30  # candidates shown to the reranker


class MethodError(ValueError):
    pass


@dataclass(frozen=True)
class Method:
    spec: str
    kind: str  # dense | bm25 | rrf | wrrf | split
    param: float | None = None
    dedupe: bool = False
    rerank: bool = False  # the caller applies an LLM reranker to the top candidates

    @property
    def needs_bm25(self) -> bool:
        return self.kind != "dense"

    @property
    def needs_dense(self) -> bool:
        return self.kind != "bm25"


def parse_method(spec: str) -> Method:
    body, *flags = spec.split("+")
    if any(f not in ("dedupe", "rerank") for f in flags) or len(set(flags)) != len(flags):
        raise MethodError(f"{spec!r}: only '+dedupe' and '+rerank' may follow the method")
    dedupe, rerank = "dedupe" in flags, "rerank" in flags
    kind, colon, arg = body.partition(":")
    if kind in ("dense", "bm25", "rrf"):
        if colon:
            raise MethodError(f"{spec!r}: {kind} takes no parameter")
        return Method(spec, kind, None, dedupe, rerank)
    if kind in ("wrrf", "split"):
        try:
            value = float(arg)
        except ValueError as exc:
            raise MethodError(f"{spec!r}: expected {kind}:<number>") from exc
        if kind == "wrrf" and value <= 0:
            raise MethodError(f"{spec!r}: the BM25 weight must be > 0")
        if kind == "split" and (value < 0 or value != int(value)):
            raise MethodError(f"{spec!r}: split needs a whole number of BM25 hits")
        return Method(spec, kind, value, dedupe, rerank)
    raise MethodError(f"{spec!r}: unknown method (dense, bm25, rrf, wrrf:<w>, split:<n>)")


@dataclass
class TeaserIndex:
    """Teasers of every video (chunk id -> originals) and the original chunks as Hits."""

    teasers: dict[int, tuple[int, ...]] = field(default_factory=dict)
    originals: dict[int, Hit] = field(default_factory=dict)

    @classmethod
    def build(
        cls,
        session: Session,
        threshold: float = dedupe_mod.DEFAULT_THRESHOLD,
        video_ids: Sequence[str] | None = None,
    ) -> "TeaserIndex":
        query = preferred_chunks_query().join(Video, Video.id == TranscriptChunk.video_id)
        query = query.add_columns(Video.youtube_video_id)
        if video_ids:
            query = query.where(Video.youtube_video_id.in_(list(video_ids)))
        by_video: dict[str, list[Hit]] = {}
        for chunk, youtube_id in session.execute(query.order_by(TranscriptChunk.id)):
            by_video.setdefault(youtube_id, []).append(legs._hit(chunk, youtube_id, 0.0, 0))
        index = cls()
        for chunks in by_video.values():
            found = dedupe_mod.find_teasers(chunks, threshold)
            if found:
                index.teasers.update(found)
                by_id = {c.chunk_id: c for c in chunks}
                for originals in found.values():
                    for cid in originals:
                        index.originals[cid] = by_id[cid]
        return index

    def apply(self, hits: Sequence[Hit]) -> list[Hit]:
        return dedupe_mod.dedupe_hits(hits, self.teasers, self.originals)


def combine(
    method: Method,
    bm25_hits: Sequence[Hit],
    dense_hits: Sequence[Hit],
    k: int,
    teaser_index: TeaserIndex | None = None,
) -> list[Hit]:
    """Pure: the final top `k` from the two candidate lists."""
    if method.kind == "dense":
        merged = list(dense_hits)
    elif method.kind == "bm25":
        merged = list(bm25_hits)
    elif method.kind == "rrf":
        merged = rrf([bm25_hits, dense_hits])
    elif method.kind == "wrrf":
        merged = weighted_rrf([bm25_hits, dense_hits], [method.param or 1.0, 1.0])
    else:
        merged = fixed_split(bm25_hits, dense_hits, int(method.param or 0), k=CANDIDATES)
    if method.dedupe and teaser_index is not None:
        merged = teaser_index.apply(merged)
    return merged[:k]


def retrieve(
    session: Session,
    query: str,
    query_vec: Sequence[float] | None,
    method: Method,
    k: int = 8,
    video_ids: Sequence[str] | None = None,
    teaser_index: TeaserIndex | None = None,
    candidates: int = CANDIDATES,
    reranker: Callable[[str, Sequence[Hit]], list[Hit]] | None = None,
    speakers: Sequence[str] | None = None,
) -> list[Hit]:
    """Run the legs the method needs and combine them; `+rerank` reorders the top candidates.
    `speakers` restricts both legs to chunks tagged with one of those people."""
    bm25_hits = (
        legs.bm25(session, query, candidates, video_ids=video_ids, speakers=speakers)
        if method.needs_bm25
        else []
    )
    if method.needs_dense:
        if query_vec is None:
            raise MethodError(f"{method.spec} needs a query vector")
        dense_hits = legs.dense(
            session, query_vec, candidates, video_ids=video_ids, speakers=speakers
        )
    else:
        dense_hits = []
    if method.rerank and reranker is not None:
        pool = combine(method, bm25_hits, dense_hits, max(k, RERANK_POOL), teaser_index)
        return reranker(query, pool)[:k]
    return combine(method, bm25_hits, dense_hits, k, teaser_index)
