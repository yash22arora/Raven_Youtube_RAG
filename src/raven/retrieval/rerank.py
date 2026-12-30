"""LLM listwise reranker (gpt-4.1-mini): reorder the fused top candidates for one question.

The model sees the question and a numbered list of candidates (chapter title, speaker names, the
chunk text cut to ~`words` words) and returns the numbers best first as JSON. The result is
only ever a permutation of the input:

  - numbers that are not in the list, repeated numbers and non-numbers are ignored;
  - candidates the model forgot keep their fused order, after the ones it ranked;
  - malformed output (not JSON, no list) returns the fused order unchanged.

Calls go through the cache of the model passed in (`DBCachedJSON`), keyed by the exact prompt
(so by prompt version, question and candidates).
"""

from collections.abc import Sequence
from dataclasses import replace

from raven.llm import JSONModel, Usage, cost_usd
from raven.retrieval.types import Hit

RERANK_VERSION = "rerank_v1"

SYSTEM = f"""You rank transcript passages by how well they answer a question. ({RERANK_VERSION})
Passages come from finance and technology YouTube videos, mostly interviews. Each has a number, a \
chapter title (may be missing), the people speaking, and the text.

Return JSON: {{"ranking": [numbers]}} with the passage numbers, best first. Put first the \
passage where the question is actually answered by the right person (if the question names a \
person or asks how someone answered, prefer passages where that person speaks). Passages that \
only mention the topic come after. List every number once."""


def trim(text: str, words: int) -> str:
    parts = text.split()
    return " ".join(parts[:words]) + (" ..." if len(parts) > words else "")


def build_prompt(question: str, hits: Sequence[Hit], words: int) -> str:
    lines = [f"Question: {question}", ""]
    for i, hit in enumerate(hits, start=1):
        chapter = hit.topics[0] if hit.topics else "-"
        who = ", ".join(hit.speakers) if hit.speakers else "-"
        lines.append(f"[{i}] chapter: {chapter} | speakers: {who}\n{trim(hit.text, words)}")
    return "\n\n".join(lines)


def apply_ranking(hits: Sequence[Hit], raw: object) -> list[Hit]:
    """Pure: the hits reordered by the model's `{"ranking": [...]}`, falling back safely."""
    order: list[int] = []
    ranking = raw.get("ranking") if isinstance(raw, dict) else None
    if isinstance(ranking, list):
        for item in ranking:
            if isinstance(item, bool) or not isinstance(item, int | float | str):
                continue
            try:
                n = int(item)
            except (TypeError, ValueError):
                continue
            if 1 <= n <= len(hits) and n - 1 not in order:
                order.append(n - 1)
    order += [i for i in range(len(hits)) if i not in order]
    return [replace(hits[i], rank=rank) for rank, i in enumerate(order, start=1)]


class LLMReranker:
    """`reranker(question, hits) -> hits`; remembers what it cost (tokens actually paid)."""

    def __init__(self, model: JSONModel, words: int = 120, top: int = 30) -> None:
        self.model = model
        self.words = words
        self.top = top
        self.calls = 0
        self.cost_usd = 0.0
        self.seconds: list[float] = []

    def __call__(self, question: str, hits: Sequence[Hit]) -> list[Hit]:
        import time

        head, tail = list(hits[: self.top]), list(hits[self.top :])
        if len(head) < 2:
            return list(hits)
        before = getattr(self.model, "usage", None) or Usage()
        started = time.monotonic()
        misses = getattr(self.model, "misses", None)
        try:
            raw = self.model(SYSTEM, build_prompt(question, head, self.words))
        except Exception:  # a failed call must not fail the search
            raw = None
        if misses is None or getattr(self.model, "misses", 0) > misses:  # a paid, uncached call
            self.seconds.append(time.monotonic() - started)
        after = getattr(self.model, "usage", None) or Usage()
        self.calls += 1
        self.cost_usd += (
            cost_usd(
                getattr(self.model, "model", "gpt-4.1-mini"),
                Usage(
                    after.input_tokens - before.input_tokens,
                    after.output_tokens - before.output_tokens,
                ),
            )
            or 0.0
        )
        ranked = apply_ranking(head, raw)
        return [replace(h, rank=i) for i, h in enumerate([*ranked, *tail], start=1)]
