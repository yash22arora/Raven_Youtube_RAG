from raven.llm import FileCachedJSON, Usage, cost_usd


def test_file_cache_pays_once_per_prompt(tmp_path):
    calls = []

    class Fake:
        model = "m"
        usage = Usage()

        def __call__(self, system, user):
            calls.append(user)
            self.usage = Usage(self.usage.input_tokens + 100, self.usage.output_tokens + 10)
            return {"n": len(calls)}

    path = tmp_path / "cache.jsonl"
    cached = FileCachedJSON(Fake(), path)
    assert cached("s", "u1") == {"n": 1}
    assert cached("s", "u1") == {"n": 1}  # from the cache
    assert cached("s", "u2") == {"n": 2}
    assert calls == ["u1", "u2"]
    assert cached.hits == 1 and cached.misses == 2
    # a new process reads the same file
    again = FileCachedJSON(Fake(), path)
    assert again("s", "u2") == {"n": 2} and again.misses == 0


def test_cost_usd_uses_the_price_table():
    assert cost_usd("gpt-4.1-mini", Usage(1_000_000, 1_000_000)) == 0.40 + 1.60
    assert cost_usd("unknown-model", Usage(10, 10)) is None
