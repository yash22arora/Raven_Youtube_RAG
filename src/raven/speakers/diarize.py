"""Who speaks when: speaker diarization with pyannote, run locally.

The result is anonymous speaker turns (raven.speakers.turns.Turn) and one voice embedding per
label (used later to recognise the same person in other episodes). The text is not touched.

Like YouTube, the model sits behind an interface (`Diarizer`) so the pipeline and the tests use
fakes. pyannote, torch and soundfile are imported inside `PyannoteDiarizer` only: the base
install works without them (`uv sync --extra diarize` adds them).

Rules (the tests check each one):

    D1. Turns come from the annotation's tracks as Turn(start, end, label), times rounded to
        3 decimals, in the annotation's order.
    D2. Embedding rows follow the order of the annotation's labels(); a label without a usable
        row (missing, or containing NaN/inf) simply has no embedding.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from raven.speakers.turns import Turn

DEFAULT_MODEL = "pyannote/speaker-diarization-community-1"


@dataclass
class DiarizationResult:
    turns: list[Turn]
    embeddings: dict[str, list[float]]  # label -> voice embedding
    model: str


class Diarizer(Protocol):
    def diarize(self, audio_path: Path) -> DiarizationResult: ...


def result_from_annotation(
    annotation: Any, embeddings: Sequence[Sequence[float]] | None, model: str
) -> DiarizationResult:
    """Turns and embeddings from a pyannote-like annotation (D1, D2).

    `annotation` needs `itertracks(yield_label=True)` yielding (segment, track, label) with
    `segment.start` / `segment.end`, and `labels()`. `embeddings` is any 2-D array-like
    (numpy included), or None.
    """
    turns = [
        Turn(round(float(seg.start), 3), round(float(seg.end), 3), str(label))
        for seg, _track, label in annotation.itertracks(yield_label=True)
    ]
    vectors: dict[str, list[float]] = {}
    if embeddings is not None:
        for label, row in zip(annotation.labels(), embeddings, strict=False):
            values = [float(x) for x in row]
            if values and all(math.isfinite(x) for x in values):
                vectors[str(label)] = values
    return DiarizationResult(turns, vectors, model)


class PyannoteDiarizer:
    """Adapter over pyannote.audio (v4). Runs on the Mac's GPU (mps) when there is one."""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        token: str | None = None,
        device: str | None = None,
    ) -> None:
        self._model = model
        self._token = token or None
        self._device = device
        self._pipeline: Any = None

    def _load(self) -> Any:
        if self._pipeline is None:
            import torch
            from pyannote.audio import Pipeline

            pipeline = Pipeline.from_pretrained(self._model, token=self._token)
            device = self._device or ("mps" if torch.backends.mps.is_available() else "cpu")
            self._pipeline = pipeline.to(torch.device(device))
        return self._pipeline

    def diarize(self, audio_path: Path) -> DiarizationResult:
        import soundfile
        import torch

        pipeline = self._load()
        # Load the audio ourselves (channels, samples) so pyannote does not need torchcodec.
        samples, sample_rate = soundfile.read(str(audio_path), dtype="float32", always_2d=True)
        audio = {"waveform": torch.from_numpy(samples.T.copy()), "sample_rate": sample_rate}
        output = pipeline(audio)
        annotation = getattr(output, "speaker_diarization", output)
        embeddings = getattr(output, "speaker_embeddings", None)
        return result_from_annotation(annotation, embeddings, self._model)
