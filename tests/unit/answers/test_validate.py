"""Tests for Yash's citation validator (TODO(yash) in raven/answers/validate.py).

Run with `uv run pytest -m todo_yash -q`; they fail with NotImplementedError until `validate()`
exists. Rules V1-V6 are in the module docstring and docs/guides/phase-3.md. Evidence comes from
tests/unit/answers/conftest.py (the CIBIL-myth stretch of YRCwfsryyLg).
"""

import pytest

from raven.answers.validate import Citation, validate
from tests.unit.answers.conftest import BHAVESH, RAJ, cite, claim

pytestmark = pytest.mark.todo_yash


def codes(verdict) -> set[str]:
    return {i.code for i in verdict.issues}


def only(claims, evidence, **kw):
    verdicts = validate(claims, evidence, **kw)
    assert len(verdicts) == len(claims)
    return verdicts[0] if len(claims) == 1 else verdicts


# ---- shape


def test_one_verdict_per_claim_in_order_and_ok_means_no_issues(evidence):
    good = claim(cite(907.7, 914.0, BHAVESH), cid=7)
    bad = claim(cid=8)
    v7, v8 = validate([good, bad], evidence)
    assert (v7.claim_id, v7.ok, v7.issues) == (7, True, [])
    assert (v8.claim_id, v8.ok) == (8, False) and v8.issues


def test_a_claim_with_several_good_citations_is_ok(evidence):
    c = claim(cite(883.9, 895.0, RAJ), cite(907.7, 914.0, BHAVESH, "checking your own CIBIL"))
    assert only([c], evidence).ok


# ---- V1


def test_v1_uncited_claim(evidence):
    v = only([claim()], evidence)
    assert not v.ok and codes(v) == {"V1"}


# ---- V2


def test_v2_timestamp_outside_all_evidence(evidence):
    v = only([claim(cite(2000.0, 2010.0))], evidence)
    assert codes(v) == {"V2"}


def test_v2_other_video_has_no_evidence(evidence):
    v = only([claim(cite(900.0, 910.0, video_id="someOtherVid"))], evidence)
    assert codes(v) == {"V2"}


def test_v2_inside_the_tolerance_is_ok(evidence):
    # the evidence ends at 940 s: 941.5 is 1.5 s past it, inside the default 2 s
    assert only([claim(cite(941.5, 944.0))], evidence).ok
    assert only([claim(cite(877.0, 878.5))], evidence).ok


def test_v2_outside_the_tolerance_and_tolerance_is_a_parameter(evidence):
    assert codes(only([claim(cite(943.0, 950.0))], evidence)) == {"V2"}
    assert only([claim(cite(943.0, 950.0))], evidence, tolerance=5.0).ok


# ---- V3


@pytest.mark.parametrize(
    "quote",
    [
        "Checking your own CIBIL score means checking your own financial health.",
        "checking your own cibil score means checking your own financial health",
        "Checking your own CIBIL score, means checking your own financial health!",
        "Checking your own CIBIL score [music] means checking your own financial health",
        ">> Checking your own CIBIL score means checking your own financial health",
        "checking   your own CIBIL score\nmeans checking your own financial health",
    ],
)
def test_v3_quote_differing_only_in_punctuation_tags_case_or_spacing_is_ok(evidence, quote):
    # the words sit on two caption lines (907.7 and 910.1), both Bhavesh's
    assert only([claim(cite(907.7, 914.0, BHAVESH, quote))], evidence).ok


def test_v3_one_changed_word(evidence):
    quote = "Checking your own CIBIL score means checking your own financial wealth"
    v = only([claim(cite(907.7, 914.0, BHAVESH, quote))], evidence)
    assert "V3" in codes(v) and not v.ok


def test_v3_quote_that_is_not_in_the_cited_span(evidence):
    # real words, but from a minute later in the episode than the span cited
    v = only([claim(cite(883.9, 895.0, RAJ, "have no impact"))], evidence)
    assert "V3" in codes(v)


# ---- V4


def test_v4_bhavesh_words_credited_to_raj(evidence):
    v = only([claim(cite(904.8, 907.7, RAJ, "It does not happen that way"))], evidence)
    assert codes(v) == {"V4"}


def test_v4_quote_over_two_lines_of_one_speaker_is_ok(evidence):
    quote = "I am checking my weight every day and hence my weight will increase or decrease"
    assert only([claim(cite(900.2, 904.8, BHAVESH, quote))], evidence).ok


def test_v4_quote_across_a_speaker_change(evidence):
    # "...financial health." is Bhavesh's, "So it doesn't affect my credit score at all, right?"
    # is Raj's: no single person said the whole quote
    quote = "checking your own financial health. So it doesn't affect my credit score at all"
    for credited in (BHAVESH, RAJ):
        v = only([claim(cite(910.1, 916.9, credited, quote))], evidence)
        assert "V4" in codes(v), credited


def test_a_quote_without_a_credited_speaker_needs_no_speaker_check(evidence):
    assert only(
        [claim(cite(910.1, 914.0, None, "checking your own financial health"))], evidence
    ).ok


# ---- V5


def test_v5_unknown_voice_credited_by_name(evidence):
    from dataclasses import replace

    ev = evidence[0]
    # the same words, but the voice behind them is a named-but-unknown person
    speakers = ["Mystery Voice" if n == BHAVESH else n for n in ev.speakers]
    ev = replace(ev, speakers=speakers, attribution={**ev.attribution, "Mystery Voice": "unknown"})
    c = claim(cite(907.7, 914.0, "Mystery Voice", "checking your own financial health"))
    assert codes(only([c], [ev])) == {"V5"}


def test_v5_a_name_the_evidence_never_heard_of(evidence):
    v = only(
        [claim(cite(907.7, 914.0, "Somebody Else", "checking your own financial health"))], evidence
    )
    assert "V5" in codes(v)


def test_v5_probable_names_may_be_credited(evidence):
    from dataclasses import replace

    ev = replace(evidence[0], attribution={RAJ: "verified", BHAVESH: "probable"})
    assert only([claim(cite(907.7, 914.0, BHAVESH, "checking your own financial health"))], [ev]).ok


# ---- V6


def test_v6_askers_leading_words_credited_to_the_answerer(leading_evidence):
    # Raj asked "So it doesn't affect my credit score at all, right?"; Bhavesh said "No, it doesn't"
    quote = "So it doesn't affect my credit score at all"
    v = only([claim(cite(913.6, 916.9, BHAVESH, quote))], leading_evidence)
    assert codes(v) == {"V6"}


def test_v6_the_answerers_own_reply_is_ok(leading_evidence):
    v = only([claim(cite(916.9, 918.5, BHAVESH, "No, it doesn't"))], leading_evidence)
    assert v.ok


def test_v6_credited_to_the_asker_is_ok(leading_evidence):
    quote = "So it doesn't affect my credit score at all"
    # diarization (wrongly) says Bhavesh, so V4 flags it; V6 must not
    v = only([claim(cite(913.6, 916.9, RAJ, quote))], leading_evidence)
    assert "V6" not in codes(v)


def test_v6_only_applies_to_leading_exchanges(evidence):
    # in a plain Q&A exchange nothing is held back from the answerer by V6
    v = only([claim(cite(907.7, 914.0, BHAVESH, "checking your own financial health"))], evidence)
    assert "V6" not in codes(v) and v.ok


# ---- several failures


def test_every_failing_rule_is_listed_not_just_the_first(evidence):
    c = claim(
        Citation(evidence[0].video_id, 2000.0, 2010.0),  # V2
        cite(904.8, 907.7, RAJ, "It does not happen that way"),  # V4
    )
    assert codes(only([c], evidence)) == {"V2", "V4"}


def test_a_changed_quote_credited_to_an_unnamed_person_gives_v3_and_v5(evidence):
    c = claim(cite(907.7, 914.0, "Somebody Else", "checking your own financial wealth"))
    assert {"V3", "V5"} <= codes(only([c], evidence))


def test_each_claim_is_judged_alone(evidence):
    ok = claim(cite(907.7, 914.0, BHAVESH), cid=1)
    bad = claim(cid=2)
    bad2 = claim(cite(2000.0, 2001.0), cid=3)
    verdicts = validate([ok, bad, bad2], evidence)
    assert [v.ok for v in verdicts] == [True, False, False]
    assert [codes(v) for v in verdicts] == [set(), {"V1"}, {"V2"}]
