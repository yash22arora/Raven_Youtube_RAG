"""Clip cutting and embedding for the voice check (the pyannote model itself is faked)."""

import numpy as np
import pytest

from raven.speakers.voicecheck import (
    MIN_CLIP_SECONDS,
    SAMPLE_RATE,
    Span,
    best_label,
    embed_spans,
    load_spans,
)


def test_load_spans_validates():
    got = load_spans([{"key": "a", "video_id": "v", "start": 1, "end": 2.5}])
    assert got == [Span("a", "v", 1.0, 2.5)]
    for bad in (
        [{"key": "a", "video_id": "v", "start": 2, "end": 1}],
        [{"key": "a", "video_id": "v", "start": 1}],
        [{"key": "a", "video_id": "v", "start": 0, "end": 1}] * 2,
    ):
        with pytest.raises(ValueError):
            load_spans(bad)


def test_embed_spans_cuts_the_clip_and_skips_short_or_bad_ones():
    wave = np.arange(10 * SAMPLE_RATE, dtype=np.float32)  # 10 s
    seen = []

    def embed(clip):
        seen.append((clip[0], len(clip)))
        return [float("nan")] if len(clip) == 2 * SAMPLE_RATE else [1.0, 0.0]

    spans = [
        Span("ok", "v", 1.0, 1.5),
        Span("short", "v", 3.0, 3.0 + MIN_CLIP_SECONDS / 2),
        Span("nan", "v", 4.0, 6.0),
        Span("tail", "v", 9.5, 12.0),  # past the end: cut at the end
    ]
    got = embed_spans(wave, spans, embed)

    assert got == {"ok": [1.0, 0.0], "short": None, "nan": None, "tail": [1.0, 0.0]}
    assert seen[0] == (SAMPLE_RATE, SAMPLE_RATE // 2)  # starts at 1 s, lasts 0.5 s
    assert seen[-1] == (9.5 * SAMPLE_RATE, SAMPLE_RATE // 2)


def test_best_label_gives_the_margin_over_the_runner_up():
    labels = {"A": [1.0, 0.0], "B": [0.6, 0.8], "C": [0.0, 1.0]}
    label, cos, margin = best_label([1.0, 0.1], labels)
    assert label == "A"
    assert cos == pytest.approx(0.995, abs=1e-3)
    assert margin == pytest.approx(cos - (0.6 + 0.08) / np.hypot(1.0, 0.1), abs=1e-6)


def test_load_mono_16k_downmixes_and_resamples(tmp_path):
    soundfile = pytest.importorskip("soundfile")
    pytest.importorskip("scipy")
    from raven.speakers.voicecheck import load_mono_16k

    t = np.arange(48_000) / 48_000  # 1 s at 48 kHz, stereo
    stereo = np.stack([np.sin(2 * np.pi * 440 * t), np.zeros_like(t)], axis=1).astype(np.float32)
    path = tmp_path / "a.wav"
    soundfile.write(str(path), stereo, 48_000)

    mono = load_mono_16k(path)
    assert mono.dtype == np.float32 and len(mono) == SAMPLE_RATE
    assert np.abs(mono).max() == pytest.approx(0.5, abs=0.02)  # the downmix halves one channel
