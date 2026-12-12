"""Builders and fakes shared by the ingestion tests."""

import random
import zlib
from collections.abc import Sequence

from raven.ingest.types import Segment


def back_to_back(texts: Sequence[str], start: float = 0.0, duration: float = 3.0) -> list[Segment]:
    """Segments with no gaps between them (each starts when the previous ends)."""
    return [Segment(t, start + i * duration, duration) for i, t in enumerate(texts)]


def every(seconds: float, count: int, duration: float = 2.0, text: str = "w") -> list[Segment]:
    """`count` segments starting at 0, seconds, 2*seconds, ... (text 'w0', 'w1', ...)."""
    return [Segment(f"{text}{i}", i * seconds, duration) for i in range(count)]


def long_transcript(n: int = 240, seed: int = 7) -> list[Segment]:
    """A realistic-ish 15-20 minute transcript: 2-5 s lines, short pauses, a few long gaps."""
    rng = random.Random(seed)
    words = [
        "nvidia",
        "gpu",
        "valuation",
        "demand",
        "capex",
        "gold",
        "hedge",
        "rupee",
        "market",
        "bahut",
        "accha",
        "hai",
    ]
    t, out = 0.0, []
    for i in range(n):
        duration = rng.uniform(2.0, 5.0)
        text = " ".join(rng.choice(words) for _ in range(rng.randint(3, 9)))
        out.append(Segment(text, round(t, 2), round(duration, 2)))
        gap = 0.0
        if rng.random() < 0.15:
            gap = rng.uniform(1.0, 3.0)  # a breath between thoughts
        if i in (80, 170):
            gap = 20.0  # an edit / topic change
        t += duration + gap
    return out


def hashing_embedder(dim: int = 32):
    """Deterministic bag-of-words embedder: same words -> same vector. Records its calls."""
    calls: list[list[str]] = []

    def embed(texts: list[str]) -> list[list[float]]:
        calls.append(list(texts))
        vectors = []
        for text in texts:
            v = [0.0] * dim
            for word in text.lower().split():
                v[zlib.crc32(word.encode()) % dim] += 1.0
            if not any(v):
                v[0] = 1.0
            vectors.append(v)
        return vectors

    embed.calls = calls  # type: ignore[attr-defined]
    return embed


def topic_embedder(topics: dict[str, Sequence[str]]):
    """One-hot embedder: a text's vector is the topic whose keywords it contains most.

    topic_embedder({"nvda": ["nvidia", "gpu"], "gold": ["gold", "hedge"]}) gives [1, 0] for
    nvidia text and [0, 1] for gold text, so distances are exactly 0 within a topic and
    exactly 1 across topics.
    """
    names = list(topics)
    calls: list[list[str]] = []

    def embed(texts: list[str]) -> list[list[float]]:
        calls.append(list(texts))
        out = []
        for text in texts:
            words = text.lower().split()
            scores = [sum(words.count(k) for k in topics[name]) for name in names]
            best = max(range(len(names)), key=lambda i: scores[i])
            out.append([1.0 if i == best else 0.0 for i in range(len(names))])
        return out

    embed.calls = calls  # type: ignore[attr-defined]
    return embed
