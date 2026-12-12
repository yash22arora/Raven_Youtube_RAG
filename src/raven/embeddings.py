"""OpenAI embeddings behind a plain callable: `embedder(texts) -> vectors`.

The chunkers and pipeline only need a function `list[str] -> list[list[float]]`, so tests pass
a fake and never reach OpenAI.
"""

from typing import Any

from raven.config import get_settings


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
