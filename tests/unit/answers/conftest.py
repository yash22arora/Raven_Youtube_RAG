"""Evidence for the validator tests, cut from the real CIBIL-myth stretch of `YRCwfsryyLg`
(tests/fixtures/answers/yrc_cibil.json: raw caption segments + the human reference turns).

Who says what, by second (the reference turns; captions are cleaned and labelled the way the
pipeline does):

  881.0-895.1  Raj Shamani   "Do you think checking CIBIL scores actually reduces your CIBIL score?
                              ... Is it a myth or truth?"
  895.1-913.6  Bhavesh Jain  "It's the biggest myth. ... checking my weight every day ... Checking
                              your own CIBIL score means checking your own financial health."
  913.6-916.7  Raj Shamani   "So it doesn't affect my credit score at all, right?"
  916.7-935.7  Bhavesh Jain  "No, it doesn't. But you apply to multiple institutions ... checking
                              your own CIBIL score regularly have no impact."
"""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from raven.answers.validate import Citation, Claim, Evidence
from raven.ingest.clean import clean_segments
from raven.ingest.types import Segment
from raven.retrieval.types import ExchangeView
from raven.speakers.turns import Turn, label_segments

VIDEO = "YRCwfsryyLg"
RAJ, BHAVESH = "Raj Shamani", "Bhavesh Jain"
DATA = Path(__file__).resolve().parents[2] / "fixtures" / "answers" / "yrc_cibil.json"


def _build(start: float, end: float, exchange_kind: str = "qa") -> Evidence:
    data = json.loads(DATA.read_text())
    segments = clean_segments(
        [Segment(s["text"], s["start"], s["duration"]) for s in data["segments"]]
    )
    turns = [Turn(t["start"], t["end"], t["label"]) for t in data["turns"]]
    labels = label_segments(segments, turns)
    keep = [i for i, s in enumerate(segments) if s.end > start and s.start < end]
    exchange = ExchangeView(
        video_id=VIDEO,
        start=882.965,
        end=941.977,
        question_start=882.965,
        question_end=896.583,
        asker=RAJ,
        answerers=(BHAVESH,),
        kind=exchange_kind,
    )
    return Evidence(
        video_id=VIDEO,
        start=start,
        end=end,
        segments=[segments[i] for i in keep],
        speakers=[labels[i] for i in keep],
        attribution={RAJ: "verified", BHAVESH: "verified"},
        exchanges=[exchange],
    )


@pytest.fixture
def evidence():
    """Evidence 880-940 s: the whole exchange."""
    return [_build(880.0, 940.0)]


@pytest.fixture
def leading_evidence():
    """Evidence 905-925 s with a `leading` exchange: Raj's 'So it doesn't affect my credit score
    at all, right?' (913.6-916.7), Bhavesh answers 'No, it doesn't.'

    The diarization 'slips' here the way pyannote did on this very episode: the leading question
    is labelled Bhavesh, so only the exchange can tell the words are Raj's.
    """
    base = _build(905.0, 925.0)
    speakers = [
        BHAVESH if 913.0 <= s.start < 916.9 else name
        for s, name in zip(base.segments, base.speakers, strict=True)
    ]
    leading = ExchangeView(
        video_id=VIDEO,
        start=913.553,
        end=935.742,
        question_start=913.553,
        question_end=916.666,
        asker=RAJ,
        answerers=(BHAVESH,),
        kind="leading",
    )
    return [replace(base, speakers=speakers, exchanges=[leading])]


def claim(*citations: Citation, cid: int = 1) -> Claim:
    return Claim(cid, "a claim", list(citations))


def cite(start, end, speaker=None, quote=None, video_id=VIDEO) -> Citation:
    return Citation(video_id, start, end, speaker, quote)
