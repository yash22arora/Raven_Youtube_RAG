"""Automatic naming v1 (step 2f+): name a video's voices without a human reference.

Rules (the tests check each one):
  N1. Voice: a label whose embedding is within VOICE_THRESHOLD (cosine) of one person's voice
      profile, and VOICE_MARGIN clear of the next person's, gets that name (method "voice").
      Profiles are the mean of a person's L2-normalised verified embeddings; roles (narrators)
      have none. Exp: Nikhil's voice is 0.92-0.95 from his profile across episodes, and nobody
      else comes above 0.42 to anyone's.
  N2. Video details: the labels still unnamed go to a small LLM in ONE call per video, with the
      title, description, chapter titles and a few lines each label said. It returns a name and
      a confidence per label. A name is kept only if it appears in those details or the label's
      lines (no invented names), or is a role ("Narrator"), and only at LLM_MIN_CONFIDENCE or
      more (method "llm").
  N3. One name per label and one label per name: names are given out in order of confidence;
      a name already given (by voice or a surer label) leaves the other label unknown. Unknown
      beats wrong: anything unsure stays unnamed, for the UI speaker check.
Proposals are "probable"; they never overwrite a verified name (the caller's job).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import numpy as np

from raven.ingest.types import Segment
from raven.speakers.exchanges import is_role
from raven.speakers.turns import Turn, label_segments

VOICE_THRESHOLD = 0.70
VOICE_MARGIN = 0.15
LLM_MIN_CONFIDENCE = 0.80
EXCERPTS_PER_LABEL = 3
EXCERPT_WORDS = 60
DESCRIPTION_CHARS = 2000


@dataclass(frozen=True, slots=True)
class LabelInfo:
    label: str
    seconds: float
    embedding: Sequence[float] | None
    excerpts: Sequence[str]  # a few things this voice said (longest turns first)


@dataclass(frozen=True, slots=True)
class Proposal:
    name: str
    method: str  # "voice" | "llm"
    confidence: float


def _unit(v: Sequence[float]) -> np.ndarray:
    a = np.asarray(v, dtype=float)
    n = np.linalg.norm(a)
    return a / n if n else a


def build_profiles(samples: Sequence[tuple[str, Sequence[float]]]) -> dict[str, np.ndarray]:
    """name -> unit voice profile from (name, embedding) samples; roles get none (N1)."""
    by_name: dict[str, list[np.ndarray]] = {}
    for name, emb in samples:
        if emb is None or is_role(name):
            continue
        by_name.setdefault(name, []).append(_unit(emb))
    return {name: _unit(np.mean(v, axis=0)) for name, v in by_name.items()}


def voice_match(
    embedding: Sequence[float] | None,
    profiles: dict[str, np.ndarray],
    threshold: float = VOICE_THRESHOLD,
    margin: float = VOICE_MARGIN,
) -> tuple[str, float] | None:
    """N1: (name, cosine) if one profile is close enough and clearly closest, else None."""
    if embedding is None or not profiles:
        return None
    e = _unit(embedding)
    sims = sorted(((float(e @ p), name) for name, p in profiles.items()), reverse=True)
    best, name = sims[0]
    second = sims[1][0] if len(sims) > 1 else -1.0
    if best >= threshold and best - second >= margin:
        return name, round(best, 3)
    return None


SYSTEM_PROMPT = """You identify the speakers in a podcast or interview video.

Each unnamed voice is a diarization label (SPEAKER_xx) with how long it speaks and a few \
things it said. Using the video title, description, chapter titles and those lines (people \
introduce guests, address each other by name, mention their own company or role), decide who \
each label is.

Only use a name that appears in the title, description, chapters or the lines. Use "Narrator" \
for a voice-over that introduces the show or a clip. If you cannot tell, give null: a wrong \
name is far worse than no name. Two labels can be split pieces of one person's voice; give the \
name only to the label you are surest of.

Answer with JSON only: {"SPEAKER_xx": {"name": "<name>" or null, "confidence": 0 to 1}, ...} \
with one entry per label you were given."""


def build_naming_prompt(
    labels: Sequence[LabelInfo], title: str, description: str, chapter_titles: Sequence[str]
) -> str:
    total = sum(x.seconds for x in labels) or 1.0
    parts = [f"Title: {title}", f"Description: {(description or '')[:DESCRIPTION_CHARS]}"]
    if chapter_titles:
        parts.append("Chapters: " + " | ".join(chapter_titles))
    parts.append("\nUnnamed voices:")
    for x in labels:
        parts.append(f"\n{x.label} ({x.seconds:.0f} s, {x.seconds / total:.0%} of the unnamed):")
        for line in list(x.excerpts)[:EXCERPTS_PER_LABEL]:
            words = line.split()
            parts.append(
                "- "
                + " ".join(words[:EXCERPT_WORDS])
                + (" ..." if len(words) > EXCERPT_WORDS else "")
            )
    return "\n".join(parts)


def _mentioned(name: str, haystack: str) -> bool:
    return name.lower() in haystack.lower()


def propose_names(
    labels: Sequence[LabelInfo],
    profiles: dict[str, np.ndarray],
    title: str,
    description: str,
    chapter_titles: Sequence[str],
    model: Callable[[str, str], dict] | None,
) -> dict[str, Proposal]:
    """N1-N3: label -> Proposal for the labels that could be named."""
    out: dict[str, Proposal] = {}
    taken: set[str] = set()
    voiced = []
    for x in labels:  # N1
        m = voice_match(x.embedding, profiles)
        if m is not None:
            voiced.append((m[1], x.label, m[0]))
    for conf, label, name in sorted(voiced, reverse=True):  # N3 for voices too
        if name not in taken:
            out[label] = Proposal(name, "voice", conf)
            taken.add(name)

    rest = [x for x in labels if x.label not in out]
    if not rest or model is None:
        return out
    answer = model(SYSTEM_PROMPT, build_naming_prompt(rest, title, description, chapter_titles))
    details = " ".join([title or "", description or "", *chapter_titles])
    offers = []
    for x in rest:  # N2
        item = answer.get(x.label) if isinstance(answer, dict) else None
        if not isinstance(item, dict):
            continue
        name, conf = item.get("name"), item.get("confidence")
        if not isinstance(name, str) or not name.strip() or not isinstance(conf, int | float):
            continue
        name = name.strip()
        grounded = is_role(name) or _mentioned(name, details + " " + " ".join(x.excerpts))
        if grounded and conf >= LLM_MIN_CONFIDENCE:
            offers.append((float(conf), x.label, name))
    for conf, label, name in sorted(offers, reverse=True):  # N3
        if name not in taken or is_role(name):
            out[label] = Proposal(name, "llm", conf)
            taken.add(name)
    return out


@dataclass
class NamingScore:
    right_seconds: float = 0.0
    wrong_seconds: float = 0.0
    unnamed_seconds: float = 0.0
    wrong_labels: list = field(default_factory=list)  # (label, truth, proposed, method)

    def add(self, o: "NamingScore") -> None:
        self.right_seconds += o.right_seconds
        self.wrong_seconds += o.wrong_seconds
        self.unnamed_seconds += o.unnamed_seconds
        self.wrong_labels += o.wrong_labels

    @property
    def total(self) -> float:
        return self.right_seconds + self.wrong_seconds + self.unnamed_seconds

    def as_dict(self) -> dict:
        t = self.total or 1.0
        return {
            "right": self.right_seconds / t,
            "wrong": self.wrong_seconds / t,
            "unnamed": self.unnamed_seconds / t,
            "wrong_labels": len(self.wrong_labels),
        }


def _same(a: str, b: str) -> bool:
    return a == b or (is_role(a) and is_role(b))


def score_naming(
    proposals: dict[str, Proposal], truth: dict[str, str], seconds: dict[str, float]
) -> NamingScore:
    """Speaking time named right / wrong / left unnamed, against verified names."""
    s = NamingScore()
    for label, true_name in truth.items():
        secs = seconds.get(label, 0.0)
        p = proposals.get(label)
        if p is None:
            s.unnamed_seconds += secs
        elif _same(p.name, true_name):
            s.right_seconds += secs
        else:
            s.wrong_seconds += secs
            s.wrong_labels.append((label, true_name, p.name, p.method))
    return s


def label_excerpts(segments: Sequence[Segment], turns: Sequence[Turn]) -> dict[str, list[str]]:
    """label -> the text of its longest runs, longest first (no names leak: raw labels)."""
    labels = label_segments(segments, list(turns))
    runs: list[tuple[str, float, list[str]]] = []
    for seg, lab in zip(segments, labels, strict=True):
        if lab is None:
            continue
        if runs and runs[-1][0] == lab:
            runs[-1] = (lab, runs[-1][1] + seg.duration, runs[-1][2] + [seg.text])
        else:
            runs.append((lab, seg.duration, [seg.text]))
    out: dict[str, list[str]] = {}
    for lab, _, texts in sorted(runs, key=lambda r: -r[1]):
        out.setdefault(lab, []).append(" ".join(texts))
    return out
