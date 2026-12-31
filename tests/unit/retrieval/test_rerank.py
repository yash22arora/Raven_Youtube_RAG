import pytest

from raven.retrieval.rerank import SYSTEM, LLMReranker, apply_ranking, build_prompt, trim
from raven.retrieval.search import MethodError, parse_method
from raven.retrieval.types import Hit


def hits(n=4):
    return [
        Hit(chunk_id=i, video_id="v", start=float(i), end=i + 1.0, text=f"text {i}")
        for i in range(1, n + 1)
    ]


def ids(hs):
    return [h.chunk_id for h in hs]


def test_ordering_follows_the_model():
    out = apply_ranking(hits(), {"ranking": [3, 1, 4, 2]})
    assert ids(out) == [3, 1, 4, 2] and [h.rank for h in out] == [1, 2, 3, 4]


def test_unknown_repeated_and_non_numbers_are_ignored_and_missing_keep_fused_order():
    out = apply_ranking(hits(), {"ranking": [3, 9, 3, "x", None, True, 0, "2"]})
    assert ids(out) == [3, 2, 1, 4]


def test_malformed_output_falls_back_to_the_fused_order():
    for raw in (None, {}, {"ranking": "1,2"}, {"ranking": None}, [1, 2], "oops"):
        assert ids(apply_ranking(hits(), raw)) == [1, 2, 3, 4]


def test_prompt_numbers_candidates_and_trims_text():
    h = Hit(1, "v", 0, 1, text="w " * 200, topics=("Credit scores",), speakers=("Raj", "Bhavesh"))
    prompt = build_prompt("why?", [h], words=10)
    assert "[1] chapter: Credit scores | speakers: Raj, Bhavesh" in prompt
    assert prompt.endswith("w w ...") and trim("a b c", 5) == "a b c"
    assert "[1] chapter: -" in build_prompt("q", [Hit(1, "v", 0, 1, text="t")], 5)


class Model:
    model = "gpt-4.1-mini"

    def __init__(self, raw):
        self.raw, self.calls = raw, []

    def __call__(self, system, user):
        self.calls.append((system, user))
        if isinstance(self.raw, Exception):
            raise self.raw
        return self.raw


def test_reranker_only_reorders_the_top_and_keeps_the_tail():
    model = Model({"ranking": [2, 1]})
    out = LLMReranker(model, top=2)("q", hits(4))
    assert ids(out) == [2, 1, 3, 4] and [h.rank for h in out] == [1, 2, 3, 4]
    assert model.calls[0][0] == SYSTEM


def test_reranker_survives_a_failing_model_and_skips_single_candidates():
    assert ids(LLMReranker(Model(RuntimeError("down")))("q", hits(3))) == [1, 2, 3]
    model = Model({"ranking": [1]})
    assert ids(LLMReranker(model)("q", hits(1))) == [1] and model.calls == []


def test_method_flags():
    m = parse_method("rrf+dedupe+rerank")
    assert (m.kind, m.dedupe, m.rerank) == ("rrf", True, True)
    assert parse_method("dense+rerank").rerank and not parse_method("dense").rerank
    for bad in ("dense+nope", "dense+dedupe+dedupe", "wrrf:x", "split:1.5", "bm25:2", "foo"):
        with pytest.raises(MethodError):
            parse_method(bad)
