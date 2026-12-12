from types import SimpleNamespace

from raven.embeddings import OpenAIEmbedder


class FakeClient:
    """Mimics openai.OpenAI().embeddings.create; the vector of a text is [len(text)]."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.embeddings = SimpleNamespace(create=self._create)

    def _create(self, model: str, input: list[str]):
        self.calls.append(list(input))
        # return in reverse order to prove the embedder re-sorts by index
        data = [SimpleNamespace(index=i, embedding=[float(len(t))]) for i, t in enumerate(input)]
        return SimpleNamespace(data=list(reversed(data)))


def test_batches_and_preserves_order() -> None:
    client = FakeClient()
    embedder = OpenAIEmbedder(client=client, batch_size=2)
    texts = ["a", "bb", "ccc", "dddd", "eeeee"]
    assert embedder(texts) == [[1.0], [2.0], [3.0], [4.0], [5.0]]
    assert [len(c) for c in client.calls] == [2, 2, 1]


def test_empty_text_sent_as_space() -> None:
    client = FakeClient()
    assert OpenAIEmbedder(client=client)(["", "x"]) == [[1.0], [1.0]]
    assert client.calls == [[" ", "x"]]


def test_no_texts_no_request() -> None:
    client = FakeClient()
    assert OpenAIEmbedder(client=client)([]) == []
    assert client.calls == []


def test_construction_does_not_create_a_client() -> None:
    assert OpenAIEmbedder()._client is None
