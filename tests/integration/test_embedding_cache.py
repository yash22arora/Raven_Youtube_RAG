"""The Postgres-backed cache survives across embedder instances (i.e. across CLI runs)."""

import pytest

from raven.config import EMBEDDING_DIM
from raven.embeddings import CachedEmbedder, PostgresEmbeddingStore

pytestmark = pytest.mark.integration


class FakeEmbedder:
    model = "fake-model"

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def __call__(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [[float(len(t))] + [0.5] * (EMBEDDING_DIM - 1) for t in texts]


def test_vectors_round_trip_through_postgres(db_session):
    first_run = FakeEmbedder()
    vectors = CachedEmbedder(first_run, PostgresEmbeddingStore(db_session))(["nvidia", "gold"])

    second_run = FakeEmbedder()  # a new embedder, as in a later `raven ingest chunk` run
    again = CachedEmbedder(second_run, PostgresEmbeddingStore(db_session))(["gold", "nvidia"])

    assert second_run.calls == []
    assert again[0] == pytest.approx(vectors[1])  # stored as float32, so compare approximately
    assert again[1] == pytest.approx(vectors[0])


def test_storing_the_same_text_twice_is_harmless(db_session):
    store = PostgresEmbeddingStore(db_session)
    store.put_many("fake-model", {"h1": [0.1] * EMBEDDING_DIM})
    store.put_many("fake-model", {"h1": [0.1] * EMBEDDING_DIM})  # no unique-key error
    assert set(store.get_many("fake-model", ["h1", "missing"])) == {"h1"}
