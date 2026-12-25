import pytest

from raven.llm import DBCachedJSON
from raven.models import LLMCache

pytestmark = pytest.mark.integration


def test_db_cache_pays_once_per_prompt_and_survives_a_new_wrapper(db_session):
    calls = []

    class Fake:
        model = "gpt-test"

        def __call__(self, system, user):
            calls.append(user)
            return {"n": len(calls)}

    cached = DBCachedJSON(Fake(), db_session)
    assert cached("s", "u") == {"n": 1}
    assert cached("s", "u") == {"n": 1}
    assert DBCachedJSON(Fake(), db_session)("s", "u") == {"n": 1}
    assert calls == ["u"] and (cached.hits, cached.misses) == (1, 1)
    assert db_session.query(LLMCache).count() == 1
