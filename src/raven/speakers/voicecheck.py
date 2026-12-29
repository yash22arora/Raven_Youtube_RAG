"""Voice evidence for short clips (2f, "voice check of short questions"), step 1: measure.

The wrong askers left after Exp 7 are 0.5-1 s questions that pyannote gave to the wrong voice.
Before any rule uses voice evidence, we measure how well a clip that short identifies its
speaker: embed the clip with the SAME embedding model the diarization pipeline used (so it lives
in the same space as the per-label voice embeddings stored in `video_speakers`), then compare it
with every label of that video.

This module is the Mac side: `speakers embed-clips` reads a spans file (video, start, end, key),
cuts each clip from the audio in `data/audio/`, embeds it and writes `key -> vector` to JSON.
The analysis happens offline on the exports, so the spans and the scoring can change without
another run on the Mac.

Clips are cut from mono 16 kHz audio (what pyannote's embedding models expect). A clip shorter
than MIN_CLIP_SECONDS, or whose embedding comes back non-finite, gets no vector (None).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

SAMPLE_RATE = 16_000
MIN_CLIP_SECONDS = 0.25

# mono 16 kHz samples of one clip -> one embedding
EmbedClip = Callable[[np.ndarray], Sequence[float]]


@dataclass(frozen=True)
class Span:
    key: str
    video_id: str  # YouTube id
    start: float
    end: float


def load_spans(rows: Sequence[dict[str, Any]]) -> list[Span]:
    spans, seen = [], set()
    for i, r in enumerate(rows):
        try:
            span = Span(str(r["key"]), str(r["video_id"]), float(r["start"]), float(r["end"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"span {i}: needs key, video_id, start, end ({exc})") from exc
        if span.end <= span.start:
            raise ValueError(f"span {span.key!r}: end must be after start")
        if span.key in seen:
            raise ValueError(f"span {span.key!r}: duplicate key")
        seen.add(span.key)
        spans.append(span)
    return spans


def load_mono_16k(path: Path) -> np.ndarray:
    """The whole file as mono float32 at 16 kHz."""
    from math import gcd

    import soundfile
    from scipy.signal import resample_poly

    samples, rate = soundfile.read(str(path), dtype="float32", always_2d=True)
    mono = samples.mean(axis=1)
    if rate != SAMPLE_RATE:
        g = gcd(SAMPLE_RATE, int(rate))
        mono = resample_poly(mono, SAMPLE_RATE // g, int(rate) // g).astype(np.float32)
    return mono


def embed_spans(
    wave: np.ndarray, spans: Sequence[Span], embed: EmbedClip
) -> dict[str, list[float] | None]:
    """key -> embedding of wave[start:end] (None if too short or non-finite)."""
    out: dict[str, list[float] | None] = {}
    for s in spans:
        a, b = int(s.start * SAMPLE_RATE), int(min(s.end, len(wave) / SAMPLE_RATE) * SAMPLE_RATE)
        if (b - a) / SAMPLE_RATE < MIN_CLIP_SECONDS:
            out[s.key] = None
            continue
        vec = np.asarray(embed(wave[a:b]), dtype=np.float64).ravel()
        out[s.key] = vec.tolist() if vec.size and np.all(np.isfinite(vec)) else None
    return out


class PyannoteClipEmbedder:
    """The diarization pipeline's own speaker-embedding model, applied to one clip at a time.

    pyannote.audio's SpeakerDiarization keeps it as `_embedding` (a PretrainedSpeakerEmbedding:
    waveforms (batch, channel, samples) -> (batch, dim)). Using it, not a separately loaded
    model, keeps clip vectors comparable with the pipeline's `speaker_embeddings`.
    """

    def __init__(self, model: str, token: str | None = None, device: str | None = None) -> None:
        from raven.speakers.diarize import PyannoteDiarizer

        self._diarizer = PyannoteDiarizer(model=model, token=token, device=device)
        self._embedding: Any = None

    def __call__(self, clip: np.ndarray) -> Sequence[float]:
        import torch

        if self._embedding is None:
            pipeline = self._diarizer._load()
            embedding = getattr(pipeline, "_embedding", None)
            if embedding is None:
                raise RuntimeError(
                    "this pyannote pipeline has no `_embedding`; can't embed clips with it"
                )
            self._embedding = embedding
        waveforms = torch.from_numpy(np.ascontiguousarray(clip, dtype=np.float32))[None, None]
        return np.asarray(self._embedding(waveforms))[0]


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    x, y = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    return float(x @ y / (np.linalg.norm(x) * np.linalg.norm(y)))


def best_label(
    vec: Sequence[float], labels: dict[str, Sequence[float]]
) -> tuple[str, float, float]:
    """(closest label, its cosine, margin over the next label)."""
    scored = sorted(((cosine(vec, v), lab) for lab, v in labels.items()), reverse=True)
    top, label = scored[0]
    margin = top - scored[1][0] if len(scored) > 1 else top
    return label, top, margin
