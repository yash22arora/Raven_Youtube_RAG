"""Diarization scoring. Rules in raven/speakers/evaluate.py."""

import pytest

from raven.speakers.evaluate import score_diarization
from raven.speakers.turns import Turn

REF = [Turn(0, 10, "Nikhil"), Turn(10, 30, "Guest")]


def test_perfect_hypothesis_with_other_label_names():
    s = score_diarization(REF, [Turn(0, 10, "SPEAKER_01"), Turn(10, 30, "SPEAKER_00")])
    assert s.der == pytest.approx(0, abs=1e-9)
    assert s.mapping == {"SPEAKER_01": "Nikhil", "SPEAKER_00": "Guest"}  # E2


def test_missed_speech():
    s = score_diarization(REF, [Turn(10, 30, "SPEAKER_00")], collar=0)
    assert s.missed == pytest.approx(10 / 30, abs=1e-3)
    assert (s.false_alarm, s.confusion) == (0, 0)


def test_false_alarm_in_silence():
    ref = [Turn(0, 10, "Nikhil")]
    s = score_diarization(ref, [Turn(0, 15, "SPEAKER_00")], collar=0)
    assert s.false_alarm == pytest.approx(0.5, abs=1e-3)  # 5 s extra over 10 s of speech


def test_one_label_for_two_people_is_confusion():
    s = score_diarization(REF, [Turn(0, 30, "SPEAKER_00")], collar=0)
    assert s.confusion == pytest.approx(10 / 30, abs=1e-3)  # Nikhil's 10 s go to the guest's label
    nikhil = next(p for p in s.speakers if p.name == "Nikhil")
    assert (nikhil.label, nikhil.coverage) == (None, 0.0)


def test_collar_forgives_boundary_disagreement():
    hyp = [Turn(0, 10.2, "SPEAKER_00"), Turn(10.2, 30, "SPEAKER_01")]
    assert score_diarization(REF, hyp, collar=0.25).der == pytest.approx(0, abs=1e-9)
    assert score_diarization(REF, hyp, collar=0).confusion > 0


def test_coverage_and_purity():
    hyp = [Turn(0, 8, "A"), Turn(8, 30, "B")]
    s = score_diarization(REF, hyp, collar=0)
    guest = next(p for p in s.speakers if p.name == "Guest")
    assert guest.label == "B"
    assert guest.coverage == pytest.approx(1.0, abs=1e-3)
    assert guest.purity == pytest.approx(20 / 22, abs=1e-3)


def test_empty_hypothesis():
    s = score_diarization(REF, [])
    assert s.missed == pytest.approx(1.0) and s.mapping == {}
