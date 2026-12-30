"""The Evidence builder is plumbing (not Yash's): names come from the diarized turns, unnamed
voices stay None, and the exchanges that overlap the span come along."""

from raven.answers.evidence import evidence_from_context
from raven.retrieval.tools import VideoContext
from raven.retrieval.types import SpeakerRef
from tests.unit.answers.conftest import BHAVESH, RAJ, _build


def test_fixture_evidence_labels_the_speakers_by_turn():
    ev = _build(905.0, 925.0)
    by_text = {s.text: n for s, n in zip(ev.segments, ev.speakers, strict=True)}
    assert by_text["checking your own financial health."] == BHAVESH
    assert by_text["all, right?"] == RAJ
    assert ev.attribution == {RAJ: "verified", BHAVESH: "verified"}
    assert ev.exchanges and ev.exchanges[0].kind == "qa"


def test_evidence_from_context_keeps_only_overlapping_segments_and_hides_unnamed():
    from raven.ingest.types import Segment
    from raven.speakers.turns import Turn

    segments = [Segment("a b", 0.0, 5.0), Segment("c d", 5.0, 5.0), Segment("e f", 20.0, 5.0)]
    ctx = VideoContext(
        video=type("V", (), {"youtube_video_id": "vid"})(),
        segments=segments,
        turns=[Turn(0.0, 5.0, "SPEAKER_00"), Turn(5.0, 10.0, "SPEAKER_01")],
        names={"SPEAKER_00": "Ann"},  # SPEAKER_01 may not be named
        people={"Ann": SpeakerRef("Ann", "verified", "host")},
    )
    ev = evidence_from_context(ctx, 0.0, 12.0)
    assert [s.text for s in ev.segments] == ["a b", "c d"]
    assert ev.speakers == ["Ann", None]
    assert ev.attribution == {"Ann": "verified"}
