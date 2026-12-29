"""Score diarization against a human reference: DER and a label -> person mapping.

The reference is a list of turns with real names (from a human pass through the episode); the
hypothesis is pyannote's turns with anonymous labels. Scoring works on 10 ms frames:

  E1. Collar: COLLAR seconds on each side of every reference boundary are not scored (people
      disagree by a few hundred ms on where a turn starts; that is not an error).
  E2. Mapping: each hypothesis label is matched to at most one reference name so that the total
      agreeing time is as large as possible (Hungarian algorithm); unmatched labels map to None.
  E3. Per scored frame with n_ref reference speakers and n_hyp hypothesis speakers:
        missed speech   = max(0, n_ref - n_hyp)
        false alarm     = max(0, n_hyp - n_ref)
        confusion       = min(n_ref, n_hyp) - (pairs that agree under the mapping)
      DER = (missed + false alarm + confusion) / reference speech, all in scored seconds.
  E4. Per person: coverage = share of their speech given to their matched label; purity = share
      of that label's speech that really is them.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import linear_sum_assignment

from raven.speakers.turns import Turn

COLLAR = 0.25
STEP = 0.01


@dataclass(frozen=True, slots=True)
class SpeakerScore:
    name: str
    label: str | None
    seconds: float
    coverage: float
    purity: float


@dataclass(frozen=True, slots=True)
class DiarizationScore:
    der: float
    missed: float
    false_alarm: float
    confusion: float
    scored_seconds: float
    mapping: dict[str, str] = field(default_factory=dict)  # hypothesis label -> reference name
    speakers: list[SpeakerScore] = field(default_factory=list)


def _frames(turns: Sequence[Turn], labels: list[str], n: int) -> np.ndarray:
    m = np.zeros((len(labels), n), dtype=bool)
    index = {label: i for i, label in enumerate(labels)}
    for t in turns:
        m[index[t.label], int(round(t.start / STEP)) : int(round(t.end / STEP))] = True
    return m


def score_diarization(
    reference: Sequence[Turn], hypothesis: Sequence[Turn], collar: float = COLLAR
) -> DiarizationScore:
    """DER, its parts, the best label -> name mapping and per-person scores (E1-E4)."""
    end = max([t.end for t in [*reference, *hypothesis]], default=0.0)
    n = int(round(end / STEP)) + 1
    names = sorted({t.label for t in reference})
    labels = sorted({t.label for t in hypothesis})
    ref = _frames(reference, names, n)
    hyp = _frames(hypothesis, labels, n)

    scored = np.ones(n, dtype=bool)
    c = int(round(collar / STEP))
    for t in reference:
        for b in (t.start, t.end):
            k = int(round(b / STEP))
            scored[max(0, k - c) : k + c] = False

    agree = (ref[:, None, :] & hyp[None, :, :] & scored).sum(axis=2) if names and labels else None
    mapping: dict[str, str] = {}
    if agree is not None:
        rows, cols = linear_sum_assignment(-agree)
        mapping = {labels[j]: names[i] for i, j in zip(rows, cols, strict=True) if agree[i, j] > 0}

    n_ref = (ref * scored).sum(axis=0) if names else np.zeros(n)
    n_hyp = (hyp * scored).sum(axis=0) if labels else np.zeros(n)
    total = n_ref.sum()
    missed = np.maximum(n_ref - n_hyp, 0).sum()
    false_alarm = np.maximum(n_hyp - n_ref, 0).sum()
    correct = sum(agree[names.index(nm), labels.index(lb)] for lb, nm in mapping.items())
    confusion = np.minimum(n_ref, n_hyp).sum() - correct

    by_name = {nm: lb for lb, nm in mapping.items()}
    speakers = []
    for i, nm in enumerate(names):
        mine = (ref[i] & scored).sum()
        lb = by_name.get(nm)
        hit = agree[i, labels.index(lb)] if lb is not None else 0
        theirs = (hyp[labels.index(lb)] & scored).sum() if lb is not None else 0
        speakers.append(
            SpeakerScore(
                name=nm,
                label=lb,
                seconds=round(float(mine) * STEP, 2),
                coverage=float(hit / mine) if mine else 0.0,
                purity=float(hit / theirs) if theirs else 0.0,
            )
        )

    def share(x: float) -> float:
        return float(x / total) if total else 0.0

    return DiarizationScore(
        der=share(missed + false_alarm + confusion),
        missed=share(missed),
        false_alarm=share(false_alarm),
        confusion=share(confusion),
        scored_seconds=round(float(total) * STEP, 2),
        mapping=mapping,
        speakers=sorted(speakers, key=lambda s: -s.seconds),
    )
