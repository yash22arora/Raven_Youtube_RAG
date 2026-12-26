"""Automatic naming v1 (2f+). Rules in raven/speakers/naming.py."""

import numpy as np

from raven.speakers.naming import (
    LabelInfo,
    Proposal,
    build_profiles,
    propose_names,
    score_naming,
    voice_match,
)

N = "Nikhil Kamath"


def vec(*xs):
    return [float(x) for x in xs]


def test_profiles_are_means_of_unit_vectors_and_skip_roles():
    p = build_profiles([(N, vec(2, 0)), (N, vec(0, 3)), ("Narrator", vec(1, 1))])
    assert set(p) == {N}
    assert np.allclose(p[N], np.array([1, 1]) / np.sqrt(2))


def test_voice_match_needs_a_threshold_and_a_clear_margin():
    profiles = build_profiles([(N, vec(1, 0, 0)), ("Guest", vec(0, 1, 0))])
    name, cosine = voice_match(vec(0.95, 0.1, 0), profiles)
    assert name == N and cosine > 0.99
    assert voice_match(vec(0.5, 0.5, 0.7), profiles) is None  # below the threshold
    close = build_profiles([(N, vec(1, 0)), ("Twin", vec(0.99, 0.14))])
    assert voice_match(vec(1, 0.07), close) is None  # two people too close to tell apart


def _labels():
    return [
        LabelInfo("SPEAKER_00", 600.0, vec(1, 0, 0), ["So tell me, Nikesh, ..."]),
        LabelInfo("SPEAKER_01", 3000.0, vec(0, 1, 0), ["I grew up in Ghaziabad ..."]),
        LabelInfo("SPEAKER_02", 30.0, vec(0, 0, 1), ["Welcome to People by WTF"]),
    ]


def test_voice_first_then_the_model_names_the_rest_from_the_video():
    profiles = build_profiles([(N, vec(1, 0, 0))])
    seen = {}

    def model(system, user):
        seen["user"] = user
        return {
            "SPEAKER_01": {"name": "Nikesh Arora", "confidence": 0.9},
            "SPEAKER_02": {"name": "Narrator", "confidence": 0.8},
        }

    got = propose_names(
        _labels(), profiles, "Nikhil Kamath x Nikesh Arora | People by WTF", "", [], model
    )
    assert got["SPEAKER_00"] == Proposal(N, "voice", 1.0)
    assert got["SPEAKER_01"] == Proposal("Nikesh Arora", "llm", 0.9)
    assert got["SPEAKER_02"] == Proposal("Narrator", "llm", 0.8)
    assert "SPEAKER_00" not in seen["user"]  # already named by voice: not asked
    assert "Nikhil Kamath x Nikesh Arora" in seen["user"]


def test_a_name_the_model_invents_is_rejected():
    # N2: a proposed name must appear in the title, description, chapters or the label's lines
    def model(system, user):
        return {"SPEAKER_01": {"name": "Sundar Pichai", "confidence": 0.95}}

    got = propose_names(_labels(), {}, "Nikhil Kamath x Nikesh Arora", "", [], model)
    assert "SPEAKER_01" not in got


def test_low_confidence_and_duplicate_names_stay_unknown():
    def model(system, user):
        return {
            "SPEAKER_00": {"name": "Nikesh Arora", "confidence": 0.6},  # below the bar
            "SPEAKER_01": {"name": "Nikesh Arora", "confidence": 0.9},
            "SPEAKER_02": {"name": "Nikesh Arora", "confidence": 0.85},  # name already taken
        }

    got = propose_names(_labels(), {}, "Nikhil Kamath x Nikesh Arora", "", [], model)
    assert got == {"SPEAKER_01": Proposal("Nikesh Arora", "llm", 0.9)}


def test_score_naming_weighs_by_speaking_time():
    truth = {"A": N, "B": "Guest", "C": "Other"}
    seconds = {"A": 100.0, "B": 50.0, "C": 10.0}
    proposals = {"A": Proposal(N, "voice", 0.9), "B": Proposal("Wrong", "llm", 0.8)}
    s = score_naming(proposals, truth, seconds)
    assert (s.right_seconds, s.wrong_seconds, s.unnamed_seconds) == (100.0, 50.0, 10.0)
    assert s.wrong_labels == [("B", "Guest", "Wrong", "llm")]
