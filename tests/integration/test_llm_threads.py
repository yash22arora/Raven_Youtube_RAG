"""The model wrappers are safe to call from several threads (the brief builder does)."""

import threading
import time
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from raven.llm import DBCachedJSON, OpenAIJSON
from raven.models import LLMCache

pytestmark = pytest.mark.integration


class SlowModel:
    model = "fake-model"

    def __init__(self):
        self.calls = 0
        self.lock = threading.Lock()

    def __call__(self, system, user):
        time.sleep(0.02)  # calls overlap
        with self.lock:
            self.calls += 1
        return {"echo": user}


def run_threads(fn, n):
    threads = [threading.Thread(target=fn, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


def test_one_session_many_threads_one_row_per_prompt(db_session):
    inner = SlowModel()
    cached = DBCachedJSON(inner, db_session)
    answers = {}

    def call(i):
        answers[i] = cached("sys", f"prompt {i % 3}")  # 3 distinct prompts, 12 calls

    run_threads(call, 12)
    assert {a["echo"] for a in answers.values()} == {"prompt 0", "prompt 1", "prompt 2"}
    rows = db_session.scalar(
        select(func.count()).select_from(LLMCache).where(LLMCache.model == "fake-model")
    )
    assert rows == 3
    assert cached.hits + cached.misses == 12 and cached.misses == inner.calls


def test_openai_usage_adds_up_across_threads():
    response = SimpleNamespace(
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=1),
        choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))],
    )

    def create(**kwargs):
        time.sleep(0.001)
        return response

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    model = OpenAIJSON("gpt-4.1-mini", client=client)
    run_threads(lambda i: [model("s", "u") for _ in range(20)], 10)
    assert (model.usage.input_tokens, model.usage.output_tokens) == (2000, 200)
