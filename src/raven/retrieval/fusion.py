"""Combining ranked lists from several legs (BM25, dense, ...). Pure functions, no DB.

All three take lists of `Hit` (best first) and return a new list of `Hit` with `rank` = 1..n and
`score` = the fused score. The Hit object kept for a chunk is the one from the first list that
contains it. Ties are broken by the better (lower) rank any leg gave the chunk, then by which
leg listed it first, then by chunk id, so the order is deterministic.

  rrf(lists, k=60)                         score = sum over lists of 1 / (k + rank)
  weighted_rrf(lists, weights, k=60)       score = sum over lists of weight / (k + rank)
  fixed_split(bm25, dense, n_bm25, k)      the first n_bm25 BM25 hits, then dense order, no
                                           duplicates, k hits in all
"""

from collections.abc import Sequence
from dataclasses import replace

from raven.retrieval.types import Hit


def weighted_rrf(
    lists: Sequence[Sequence[Hit]], weights: Sequence[float], k: int = 60
) -> list[Hit]:
    if len(lists) != len(weights):
        raise ValueError("one weight per list")
    score: dict[int, float] = {}
    first: dict[int, tuple[int, Hit]] = {}
    best_rank: dict[int, int] = {}
    for leg, (hits, weight) in enumerate(zip(lists, weights, strict=True)):
        for position, hit in enumerate(hits, start=1):
            cid = hit.chunk_id
            score[cid] = score.get(cid, 0.0) + weight / (k + position)
            first.setdefault(cid, (leg, hit))
            best_rank[cid] = min(best_rank.get(cid, position), position)
    order = sorted(score, key=lambda c: (-score[c], best_rank[c], first[c][0], c))
    return [replace(first[c][1], score=score[c], rank=i) for i, c in enumerate(order, start=1)]


def rrf(lists: Sequence[Sequence[Hit]], k: int = 60) -> list[Hit]:
    return weighted_rrf(lists, [1.0] * len(lists), k)


def fixed_split(bm25: Sequence[Hit], dense: Sequence[Hit], n_bm25: int, k: int = 5) -> list[Hit]:
    """Top `n_bm25` from BM25, the rest from dense (skipping what BM25 already gave), `k` in all.

    If a leg runs out the other fills the remaining slots. Scores are the rank positions' inverse
    (1 / position), only there to keep the list sorted; they mean nothing across legs.
    """
    out: list[Hit] = []
    seen: set[int] = set()
    for hit in bm25:
        if len(out) >= min(n_bm25, k):
            break
        if hit.chunk_id not in seen:
            seen.add(hit.chunk_id)
            out.append(hit)
    for hit in [*dense, *bm25]:
        if len(out) >= k:
            break
        if hit.chunk_id not in seen:
            seen.add(hit.chunk_id)
            out.append(hit)
    return [replace(h, rank=i, score=1.0 / i) for i, h in enumerate(out, start=1)]
