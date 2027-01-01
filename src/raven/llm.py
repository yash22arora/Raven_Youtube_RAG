"""Small JSON-answering LLM calls behind a plain callable: `model(system, user) -> dict`.

Like the embedder, callers only need the callable, so tests pass a fake and never reach
OpenAI. `FileCachedJSON` remembers every answer it has paid for, keyed by (model, sha256 of the
exact prompt), in a JSON-lines file: re-running an evaluation costs nothing for prompts it has
already seen.
"""

import hashlib
import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from raven.config import get_settings

# USD per 1M tokens (input, output). Check https://openai.com/api/pricing before relying on it;
# used only to print an estimate.
PRICES: dict[str, tuple[float, float]] = {
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1-nano": (0.10, 0.40),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-5-mini": (0.25, 2.00),
}


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


def cost_usd(model: str, usage: Usage) -> float | None:
    price = PRICES.get(model)
    if price is None:
        return None
    return (usage.input_tokens * price[0] + usage.output_tokens * price[1]) / 1_000_000


class JSONModel(Protocol):
    def __call__(self, system: str, user: str) -> dict: ...


class OpenAIJSON:
    """One chat completion in JSON mode per call; `usage` adds up the tokens paid for. Safe to call
    from several threads (the brief builder does)."""

    def __init__(self, model: str | None = None, client: Any | None = None) -> None:
        self.model = model or get_settings().question_model
        self._client = client
        self.usage = Usage()
        self._lock = threading.Lock()

    def _get_client(self) -> Any:
        if self._client is None:
            from openai import OpenAI

            self._client = OpenAI(api_key=get_settings().openai_api_key or None)
        return self._client

    def __call__(self, system: str, user: str) -> dict:
        kwargs: dict[str, Any] = {}
        if not self.model.startswith(("gpt-5", "o")):  # reasoning models take no temperature
            kwargs["temperature"] = 0
        response = self._get_client().chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_object"},
            **kwargs,
        )
        u = response.usage
        with self._lock:
            self.usage = Usage(
                self.usage.input_tokens + (u.prompt_tokens if u else 0),
                self.usage.output_tokens + (u.completion_tokens if u else 0),
            )
        try:
            return json.loads(response.choices[0].message.content or "{}")
        except json.JSONDecodeError:
            return {}


class FileCachedJSON:
    """Wraps a JSON model; answers already in `path` are returned without a call."""

    def __init__(self, inner: Any, path: str | Path) -> None:
        self.inner = inner
        self.model = getattr(inner, "model", "")
        self.path = Path(path)
        self.hits = self.misses = 0
        self._cache: dict[str, dict] = {}
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    row = json.loads(line)
                    self._cache[row["key"]] = row["answer"]

    def _key(self, system: str, user: str) -> str:
        return hashlib.sha256(f"{self.model}\n{system}\n{user}".encode()).hexdigest()

    def __call__(self, system: str, user: str) -> dict:
        key = self._key(system, user)
        if key in self._cache:
            self.hits += 1
            return self._cache[key]
        answer = self.inner(system, user)
        self.misses += 1
        self._cache[key] = answer
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"key": key, "model": self.model, "answer": answer}) + "\n")
        return answer

    @property
    def usage(self) -> Usage:
        return getattr(self.inner, "usage", Usage())


class DBCachedJSON:
    """Like FileCachedJSON, but the answers live in Postgres (`llm_cache`), for the pipeline.

    Safe to call from several threads sharing one session: the session is only touched under a
    lock, and the model call itself runs outside it (so calls overlap)."""

    def __init__(self, inner: Any, session: Any) -> None:
        self.inner = inner
        self.model = getattr(inner, "model", "")
        self.session = session
        self.hits = self.misses = 0
        self._lock = threading.Lock()

    def __call__(self, system: str, user: str) -> dict:
        from raven.models import LLMCache

        key = hashlib.sha256(f"{system}\n{user}".encode()).hexdigest()
        with self._lock:
            row = self.session.get(LLMCache, (self.model, key))
            if row is not None:
                self.hits += 1
                return row.answer
        answer = self.inner(system, user)
        with self._lock:
            self.misses += 1
            if self.session.get(LLMCache, (self.model, key)) is None:  # another thread, same prompt
                self.session.add(LLMCache(model=self.model, prompt_hash=key, answer=answer))
                self.session.flush()
        return answer

    @property
    def usage(self) -> Usage:
        return getattr(self.inner, "usage", Usage())
