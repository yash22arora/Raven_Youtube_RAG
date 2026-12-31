"""Teaser dedupe. Pure functions, no DB.

Many episodes open with a teaser: 1-2 minutes of the best moments, cut together, played again
later in full. Both the teaser chunk and the real chunk match a question, so the same words come
back twice and the teaser's timestamp points at a trailer instead of the real moment.

Rule: inside one video, a chunk is a *teaser* when at least `threshold` of its word 8-grams
(shingles, lowercase, punctuation dropped) also occur in the text of LATER chunks of the same
video. The later chunk holding most of those shingles is the *original*. In a hit list a teaser
gives way to its original: dropped when the original is already in the list, else replaced by it
at the same rank.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import replace

from raven.retrieval.types import Hit

SHINGLE_WORDS = 8
DEFAULT_THRESHOLD = 0.2  # measured: docs/experiments/retrieval.md, Exp 1

_WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)?", re.UNICODE)


def shingles(text: str, n: int = SHINGLE_WORDS) -> set[str]:
    words = [w.lower() for w in _WORD.findall(text)]
    return {" ".join(words[i : i + n]) for i in range(len(words) - n + 1)}


def find_teasers(
    chunks: Sequence[Hit],
    threshold: float = DEFAULT_THRESHOLD,
    n: int = SHINGLE_WORDS,
    min_shared: int = 3,
) -> dict[int, tuple[int, ...]]:
    """teaser chunk id -> ids of the later chunks that hold its text, most shared shingles first.

    `chunks` are all the chunks of ONE video (one chunker). A teaser is often cut from several
    places of the episode, so it can have several originals. A chunk with fewer than `n` words
    has no shingles and is never a teaser; an original must share at least `min_shared` shingles.
    """
    ordered = sorted(chunks, key=lambda c: (c.start, c.chunk_id))
    sets = [shingles(c.text, n) for c in ordered]
    teasers: dict[int, tuple[int, ...]] = {}
    for i, chunk in enumerate(ordered):
        own = sets[i]
        if not own:
            continue
        union: set[str] = set()
        shared_by: list[tuple[int, int, int]] = []  # (-shared, start order, chunk id)
        for j in range(len(ordered)):
            if ordered[j].start < chunk.end - 1e-6:
                continue
            union |= sets[j]
            shared = len(own & sets[j])
            if shared >= min_shared:
                shared_by.append((-shared, j, ordered[j].chunk_id))
        if shared_by and len(own & union) / len(own) >= threshold:
            teasers[chunk.chunk_id] = tuple(cid for _, _, cid in sorted(shared_by))
    return teasers


def teaser_share(chunk: Hit, chunks: Sequence[Hit], n: int = SHINGLE_WORDS) -> float:
    """Share (0..1) of `chunk`'s shingles that recur in later chunks (what the threshold cuts)."""
    own = shingles(chunk.text, n)
    if not own:
        return 0.0
    union: set[str] = set()
    for other in chunks:
        if other.start >= chunk.end - 1e-6:
            union |= shingles(other.text, n)
    return len(own & union) / len(own)


def dedupe_hits(
    hits: Sequence[Hit], teasers: Mapping[int, Sequence[int]], originals: Mapping[int, Hit]
) -> list[Hit]:
    """Apply the rule to a ranked list. `teasers`: from `find_teasers` (all videos merged);
    `originals`: chunk id -> Hit for the chunks `teasers` points to (score is ignored).
    Ranks are renumbered 1..n."""
    present = {h.chunk_id for h in hits}
    out: list[Hit] = []
    used: set[int] = set()
    for hit in hits:
        candidates = teasers.get(hit.chunk_id)
        if candidates is None:
            if hit.chunk_id not in used:
                used.add(hit.chunk_id)
                out.append(hit)
            continue
        if any(c in present or c in used for c in candidates):
            continue  # an original is (or will be) in the list: the teaser gives way
        known = [c for c in candidates if c in originals]
        if not known:  # can't replace it: keep the teaser rather than lose the hit
            used.add(hit.chunk_id)
            out.append(hit)
            continue
        used.add(known[0])
        out.append(replace(originals[known[0]], score=hit.score))
    return [replace(h, rank=i) for i, h in enumerate(out, start=1)]
