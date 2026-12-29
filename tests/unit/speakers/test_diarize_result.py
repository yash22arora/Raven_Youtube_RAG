"""result_from_annotation: pyannote's output (faked) -> DiarizationResult. Rules D1, D2."""

from dataclasses import dataclass

from raven.speakers.diarize import result_from_annotation
from raven.speakers.turns import Turn


@dataclass
class Seg:
    start: float
    end: float


class FakeAnnotation:
    """The two methods of pyannote's Annotation that we use."""

    def __init__(self, tracks: list[tuple[float, float, str]]) -> None:
        self.tracks = tracks

    def itertracks(self, yield_label: bool = False):
        for i, (start, end, label) in enumerate(self.tracks):
            yield Seg(start, end), i, label

    def labels(self) -> list[str]:
        return sorted({label for _, _, label in self.tracks})


TRACKS = [(0.0, 12.3456, "SPEAKER_01"), (12.0, 30.0004, "SPEAKER_00"), (30.0, 40.0, "SPEAKER_01")]


def test_turns_keep_order_and_round_to_three_decimals():
    got = result_from_annotation(FakeAnnotation(TRACKS), None, "m")
    assert got.turns == [
        Turn(0.0, 12.346, "SPEAKER_01"),
        Turn(12.0, 30.0, "SPEAKER_00"),
        Turn(30.0, 40.0, "SPEAKER_01"),
    ]
    assert got.model == "m"
    assert got.embeddings == {}


def test_embedding_rows_follow_the_sorted_labels():
    # labels() is [SPEAKER_00, SPEAKER_01], so row 0 belongs to SPEAKER_00
    got = result_from_annotation(FakeAnnotation(TRACKS), [[1, 2], [3, 4]], "m")
    assert got.embeddings == {"SPEAKER_00": [1.0, 2.0], "SPEAKER_01": [3.0, 4.0]}


def test_unusable_rows_are_skipped_and_extra_rows_ignored():
    nan = float("nan")
    got = result_from_annotation(FakeAnnotation(TRACKS), [[nan, 1.0], [3.0, 4.0], [9.0, 9.0]], "m")
    assert got.embeddings == {"SPEAKER_01": [3.0, 4.0]}


def test_no_speech_gives_empty_result():
    got = result_from_annotation(FakeAnnotation([]), [], "m")
    assert (got.turns, got.embeddings) == ([], {})
