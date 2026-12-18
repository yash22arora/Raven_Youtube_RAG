"""CachedEmbedder: only texts never seen before (for this model) reach the real embedder."""

from raven.embeddings import CachedEmbedder, InMemoryEmbeddingStore


class CountingEmbedder:
    """Fake inner embedder: vector = [len(text)], and it records every batch it was asked for."""

    def __init__(self, model: str = "m1") -> None:
        self.model = model
        self.calls: list[list[str]] = []

    def __call__(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [[float(len(t))] for t in texts]


def test_second_call_with_same_texts_costs_nothing():
    inner = CountingEmbedder()
    cached = CachedEmbedder(inner, InMemoryEmbeddingStore())
    first = cached(["a", "bb"])
    second = cached(["a", "bb"])
    assert first == second == [[1.0], [2.0]]
    assert inner.calls == [["a", "bb"]]  # only the first call reached the model
    assert (cached.hits, cached.misses) == (2, 2)


def test_only_misses_are_sent_and_output_order_is_preserved():
    inner = CountingEmbedder()
    cached = CachedEmbedder(inner, InMemoryEmbeddingStore())
    cached(["bb"])
    assert cached(["a", "bb", "ccc"]) == [[1.0], [2.0], [3.0]]
    assert inner.calls[-1] == ["a", "ccc"]


def test_duplicate_texts_in_one_call_are_embedded_once():
    inner = CountingEmbedder()
    cached = CachedEmbedder(inner, InMemoryEmbeddingStore())
    assert cached(["x", "y", "x"]) == [[1.0], [1.0], [1.0]]
    assert inner.calls == [["x", "y"]]


def test_cache_is_per_model():
    # Vectors from different models are not comparable, so a model change must re-embed.
    store = InMemoryEmbeddingStore()
    CachedEmbedder(CountingEmbedder("m1"), store)(["a"])
    other = CountingEmbedder("m2")
    CachedEmbedder(other, store)(["a"])
    assert other.calls == [["a"]]


def test_empty_input_makes_no_call():
    inner = CountingEmbedder()
    assert CachedEmbedder(inner, InMemoryEmbeddingStore())([]) == []
    assert inner.calls == []
