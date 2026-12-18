"""OpenAI embeddings behind a plain callable: `embedder(texts) -> vectors`.

The chunkers and pipeline only need a function `list[str] -> list[list[float]]`, so tests pass
a fake and never reach OpenAI.

`CachedEmbedder` wraps any embedder and remembers every vector it has paid for, keyed by
(model, sha256 of the exact text). Re-chunking, tuning a chunker or re-running the benchmark
then only embeds texts it has never seen.
"""

import hashlib
from collections.abc import Callable, Sequence
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from raven.config import get_settings
from raven.models import EmbeddingCache


class OpenAIEmbedder:
    def __init__(
        self,
        model: str | None = None,
        client: Any | None = None,
        batch_size: int = 256,
    ) -> None:
        self.model = model or get_settings().embedding_model
        self.batch_size = batch_size
        self._client = client

    def _get_client(self) -> Any:
        """Created lazily so constructing an embedder never needs an API key."""
        if self._client is None:
            from openai import OpenAI

            self._client = OpenAI(api_key=get_settings().openai_api_key or None)
        return self._client

    def __call__(self, texts: list[str]) -> list[list[float]]:
        """Embed texts in order, `batch_size` per request.

        The API rejects empty strings, so an empty (or whitespace-only) text is sent as " ".
        Its vector is meaningless but keeps the output aligned with the input.
        """
        vectors: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            batch = [t if t.strip() else " " for t in texts[i : i + self.batch_size]]
            response = self._get_client().embeddings.create(model=self.model, input=batch)
            # The API tags each result with its input position; sort to be safe about order.
            ordered = sorted(response.data, key=lambda d: d.index)
            vectors.extend(list(d.embedding) for d in ordered)
        return vectors


def text_hash(text: str) -> str:
    """Fingerprint of the exact text. Any change in the text (even one space) is a new entry."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class EmbeddingStore(Protocol):
    def get_many(self, model: str, hashes: Sequence[str]) -> dict[str, list[float]]: ...

    def put_many(self, model: str, vectors: dict[str, list[float]]) -> None: ...


class InMemoryEmbeddingStore:
    """For tests (and anything short-lived): a dict keyed by (model, hash)."""

    def __init__(self) -> None:
        self._data: dict[tuple[str, str], list[float]] = {}

    def get_many(self, model: str, hashes: Sequence[str]) -> dict[str, list[float]]:
        return {h: self._data[(model, h)] for h in hashes if (model, h) in self._data}

    def put_many(self, model: str, vectors: dict[str, list[float]]) -> None:
        for h, vector in vectors.items():
            self._data[(model, h)] = vector


class PostgresEmbeddingStore:
    """The `embedding_cache` table. Writes go into the caller's session and are committed with
    the caller's work (chunk_videos commits once per video), so a crash never leaves a cache entry
    without the chunks that paid for it, or the other way round."""

    LOOKUP_BATCH = 1000  # keep the IN (...) list a sensible size

    def __init__(self, session: Session) -> None:
        self.session = session

    def get_many(self, model: str, hashes: Sequence[str]) -> dict[str, list[float]]:
        found: dict[str, list[float]] = {}
        for i in range(0, len(hashes), self.LOOKUP_BATCH):
            batch = list(hashes[i : i + self.LOOKUP_BATCH])
            rows = self.session.execute(
                select(EmbeddingCache.text_hash, EmbeddingCache.embedding).where(
                    EmbeddingCache.model == model, EmbeddingCache.text_hash.in_(batch)
                )
            )
            for h, vector in rows:
                found[h] = [float(x) for x in vector]
        return found

    def put_many(self, model: str, vectors: dict[str, list[float]]) -> None:
        if not vectors:
            return
        rows = [{"model": model, "text_hash": h, "embedding": v} for h, v in vectors.items()]
        # ON CONFLICT DO NOTHING: another run may have cached the same text already.
        self.session.execute(insert(EmbeddingCache).values(rows).on_conflict_do_nothing())


class CachedEmbedder:
    """Wraps an embedder; only texts not yet cached for this model are sent to it.

    `hits` / `misses` count texts served from the cache vs. paid for, for logging.
    """

    def __init__(
        self,
        inner: Callable[[list[str]], list[list[float]]],
        store: EmbeddingStore,
        model: str | None = None,
    ) -> None:
        self.inner = inner
        self.store = store
        self.model = model or getattr(inner, "model", None) or "unknown"
        self.hits = 0
        self.misses = 0

    def __call__(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        hashes = [text_hash(t) for t in texts]
        cached = self.store.get_many(self.model, list(dict.fromkeys(hashes)))

        # Texts to pay for: not cached, each distinct text once, in first-seen order.
        to_embed: dict[str, str] = {}
        for h, t in zip(hashes, texts, strict=True):
            if h not in cached and h not in to_embed:
                to_embed[h] = t
        if to_embed:
            fresh = self.inner(list(to_embed.values()))
            new_vectors = dict(zip(to_embed.keys(), fresh, strict=True))
            self.store.put_many(self.model, new_vectors)
            cached.update(new_vectors)

        self.misses += len(to_embed)
        self.hits += len(texts) - len(to_embed)
        return [cached[h] for h in hashes]
