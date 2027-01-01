"""Automatic naming v1 (step 2f+): name a video's voices without a human reference.

Rules (the tests check each one):
  N1. Voice: a label whose embedding is within VOICE_THRESHOLD (cosine) of one person's voice
      profile, and VOICE_MARGIN clear of the next person's, gets that name (method "voice").
      Profiles are the mean of a person's L2-normalised verified embeddings; roles (narrators)
      have none. Exp: Nikhil's voice is 0.92-0.95 from his profile across episodes, and nobody
      else comes above 0.42 to anyone's.
  N2. Video details: the labels still unnamed go to a small LLM in ONE call per video, with the
      title, description, chapter titles, the opening minutes (speaker-tagged, where hosts
      introduce guests) and, per label, its first and longest lines plus what was said to it
      just before it spoke ("Jaap, how did EnerVenue start?"). Titles often name companies or
      shows, not people ("EnerVenue x HiNa"); the person's own name is wanted, never a company's.
      It returns a name and a confidence per label. A name is kept only if every word of it
      appears in that label's evidence (the details, the opening, its own lines, what was said
      to it), or it is a role ("Narrator"), and only at LLM_MIN_CONFIDENCE or more ("llm").
  N3. One name per label and one label per name: names are given out in order of confidence;
      a name already given (by voice or a surer label) leaves the other label unknown. Unknown
      beats wrong: anything unsure stays unnamed, for the UI speaker check.
Proposals are "probable"; they never overwrite a verified name (the caller's job).
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import NamedTuple

import numpy as np

from raven.ingest.types import Segment
from raven.speakers.exchanges import is_role
from raven.speakers.passages import render_passage
from raven.speakers.turns import Turn, label_segments

VOICE_THRESHOLD = 0.70
VOICE_MARGIN = 0.15
LLM_MIN_CONFIDENCE = 0.80
EXCERPTS_PER_LABEL = 4
EXCERPT_WORDS = 60
DESCRIPTION_CHARS = 2000


@dataclass(frozen=True, slots=True)
class LabelInfo:
    label: str
    seconds: float
    embedding: Sequence[float] | None
    excerpts: Sequence[str]  # a few things this voice said (its first and longest runs)
    addressed: Sequence[str] = ()  # what others said just before this voice spoke


@dataclass(frozen=True, slots=True)
class Proposal:
    name: str
    method: str  # "voice" | "llm"
    confidence: float
    linked: bool = True  # N4: False = only the shared metadata backs it; ask before writing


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

Each unnamed voice is a diarization label (SPEAKER_xx) with how long it speaks, a few things \
it said, and what others said to it just before it spoke. You also get the opening minutes of \
the video with speaker tags, where hosts usually introduce their guests. Decide who each label \
is: people introduce themselves ("I'm ..."), get introduced ("joining me is ..."), and get \
addressed by name ("Jaap, how did you start?").

Titles often name companies, brands or shows rather than people ("EnerVenue x HiNa"). Find the \
person's own name; never give a company, brand or show as a person's name. If you only know \
which company a voice represents, give null.

Only use a name that appears in the title, description, chapters, the opening or the lines \
about that voice; do not rely on what you know about the company. Use "Narrator" \
for a voice-over that introduces the show or a clip. If you cannot tell, give null: a wrong \
name is far worse than no name. Two labels can be split pieces of one person's voice; give the \
name only to the label you are surest of.

Answer with JSON only: {"SPEAKER_xx": {"name": "<name>" or null, "confidence": 0 to 1}, ...} \
with one entry per label you were given."""


def build_naming_prompt(
    labels: Sequence[LabelInfo],
    title: str,
    description: str,
    chapter_titles: Sequence[str],
    opening: str = "",
    show_share: bool = True,
) -> str:
    """The naming prompt. The speaker check leaves out how long each voice speaks
    (`show_share=False`): duration says nothing about who a voice is."""
    total = sum(x.seconds for x in labels) or 1.0
    parts = [f"Title: {title}", f"Description: {(description or '')[:DESCRIPTION_CHARS]}"]
    if chapter_titles:
        parts.append("Chapters: " + " | ".join(chapter_titles))
    if opening:
        parts.append(f"\nOpening of the video:\n{opening}")
    parts.append("\nUnnamed voices:")
    for x in labels:
        if show_share:
            parts.append(
                f"\n{x.label} ({x.seconds:.0f} s, {x.seconds / total:.0%} of the unnamed):"
            )
        else:
            parts.append(f"\n{x.label}:")
        for line in list(x.excerpts)[:EXCERPTS_PER_LABEL]:
            parts.append("- said: " + _clip(line))
        for line in list(x.addressed)[:EXCERPTS_PER_LABEL]:
            parts.append("- said to it just before: " + _clip(line, last=True))
    return "\n".join(parts)


def _clip(text: str, last: bool = False) -> str:
    words = text.split()
    if len(words) <= EXCERPT_WORDS:
        return text
    if last:
        return "... " + " ".join(words[-EXCERPT_WORDS:])
    return " ".join(words[:EXCERPT_WORDS]) + " ..."


_WORD = re.compile(r"[\w'-]+", re.UNICODE)


def _grounded(name: str, evidence: str) -> bool:
    """The name appears as a phrase in the evidence (any case; "Kun Tang" also grounds
    "Tang Kun", and a hashtag "#BryanJohnson" grounds "Bryan Johnson"). Word by word isn't
    enough: a first name from one guest and a surname from another made "Bhakti Goenka"
    (naming Exp 3)."""
    have = " " + " ".join(w.lower() for w in _WORD.findall(evidence)) + " "
    words = [w.lower() for w in _WORD.findall(name)]
    if not words:
        return False
    if any(f" {' '.join(o)} " in have for o in (words, words[::-1])):
        return True
    # A hashtag or handle runs the words together ("#BryanJohnson", "@bryanjohnson"): that is a
    # match too. Only after # or @: a plain word isn't ("ravi" doesn't ground "Ra Vi").
    joined = re.escape("".join(words))
    return len(words) > 1 and re.search(rf"[#@]{joined}(?![\w'-])", evidence.lower()) is not None


def _link_words(name: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(name) if len(w) >= LINK_MIN_LETTERS}


def is_linked(name: str, label: str, links: dict[str, dict[str, int]]) -> bool:
    """N4: the transcript ties this name to this voice more strongly than to any other."""
    words = _link_words(name)
    hits = {lab: sum(n for w, n in got.items() if w in words) for lab, got in links.items()}
    mine = hits.get(label, 0)
    return mine > 0 and all(mine > n for lab, n in hits.items() if lab != label)


def propose_names(
    labels: Sequence[LabelInfo],
    profiles: dict[str, np.ndarray],
    title: str,
    description: str,
    chapter_titles: Sequence[str],
    model: Callable[[str, str], dict] | None,
    opening: str = "",
    links: dict[str, dict[str, int]] | None = None,
) -> dict[str, Proposal]:
    """N1-N4: label -> Proposal for the labels that could be named. With `links` (from
    label_evidence), an LLM name no line of the transcript ties to its voice comes back with
    linked=False: a suggestion to confirm, not a name to write. The one voice left to name
    (SOLE_SHARE) needs no line: the title names the guest of a one-on-one."""
    out: dict[str, Proposal] = {}
    taken: set[str] = set()
    voiced = []
    for x in labels:  # N1
        m = voice_match(x.embedding, profiles)
        if m is not None:
            voiced.append((m[1], x.label, m[0]))
    # N5: a voice match may name several labels as one person. pyannote can split one person
    # by recording setup (Raj Shamani talking to camera vs to his guest: two labels, naming
    # Exp 5). Each label must clear N1 against the profile on its own; a within-video
    # similarity between labels is not enough (two different panelists reach 0.62).
    for conf, label, name in sorted(voiced, reverse=True):
        out[label] = Proposal(name, "voice", conf)
        taken.add(name)

    rest = [x for x in labels if x.label not in out]
    if not rest or model is None:
        return out
    answer = model(
        SYSTEM_PROMPT, build_naming_prompt(rest, title, description, chapter_titles, opening)
    )
    details = " ".join([title or "", description or "", *chapter_titles, opening])
    offers = []
    for x in rest:  # N2
        item = answer.get(x.label) if isinstance(answer, dict) else None
        if not isinstance(item, dict):
            continue
        name, conf = item.get("name"), item.get("confidence")
        if not isinstance(name, str) or not name.strip() or not isinstance(conf, int | float):
            continue
        name = name.strip()
        evidence = " ".join([details, *x.excerpts, *x.addressed])
        grounded = is_role(name) or _grounded(name, evidence)
        if grounded and conf >= LLM_MIN_CONFIDENCE:
            offers.append((float(conf), x.label, name))
    # N4 by elimination: one guest left to name (one-on-ones) is tied by the title itself
    total = sum(x.seconds for x in labels) or 1.0
    roles = {label for _, label, name in offers if is_role(name)}
    left = [x.label for x in rest if x.label not in roles and x.seconds / total >= SOLE_SHARE]
    sole = left[0] if len(left) == 1 else None
    # only voices still unnamed compete for a link: a "Varun" said before the host's (already
    # named) voice speaks is no evidence against the guest's voice
    open_links = (
        None if links is None else {k: v for k, v in links.items() if k in {x.label for x in rest}}
    )
    for conf, label, name in sorted(offers, reverse=True):  # N3
        if name not in taken or is_role(name):
            linked = (
                open_links is None
                or is_role(name)
                or label == sole
                or is_linked(name, label, open_links)
            )
            out[label] = Proposal(name, "llm", conf, linked)
            taken.add(name)
    return out


@dataclass
class NamingScore:
    right_seconds: float = 0.0
    wrong_seconds: float = 0.0
    unnamed_seconds: float = 0.0
    wrong_labels: list = field(default_factory=list)  # (label, truth, proposed, method)
    to_check: list = field(default_factory=list)  # N4 unlinked: (label, truth, proposed, right)

    def add(self, o: "NamingScore") -> None:
        self.right_seconds += o.right_seconds
        self.wrong_seconds += o.wrong_seconds
        self.unnamed_seconds += o.unnamed_seconds
        self.wrong_labels += o.wrong_labels
        self.to_check += o.to_check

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
            "to_check_right": sum(1 for *_, ok in self.to_check if ok),
            "to_check_wrong": sum(1 for *_, ok in self.to_check if not ok),
        }


def _same(a: str, b: str) -> bool:
    return a == b or (is_role(a) and is_role(b))


def score_naming(
    proposals: dict[str, Proposal], truth: dict[str, str], seconds: dict[str, float]
) -> NamingScore:
    """Speaking time named right / wrong / left unnamed, against verified names. An unlinked
    (N4) suggestion isn't written, so it counts as unnamed; whether it was right is kept apart."""
    s = NamingScore()
    for label, true_name in truth.items():
        secs = seconds.get(label, 0.0)
        p = proposals.get(label)
        if p is not None and not p.linked:
            s.to_check.append((label, true_name, p.name, _same(p.name, true_name)))
            p = None
        if p is None:
            s.unnamed_seconds += secs
        elif _same(p.name, true_name):
            s.right_seconds += secs
        else:
            s.wrong_seconds += secs
            s.wrong_labels.append((label, true_name, p.name, p.method))
    return s


OPENING_SECONDS = 180.0
FIRST_RUNS = 2
LONGEST_RUNS = 2
ADDRESSED_RUNS = 5
HANDOFF_WORDS = 25  # the end of the run before a voice speaks: "Henning, would you like to try?"
CHAPTER_SHARE = 0.30  # a voice with this share of a chapter's speech owns its title's words
LINK_MIN_LETTERS = 3
SOLE_SHARE = 0.10  # N4: the only unnamed voice with this share of the speech needs no link
# a name said *to* someone: "Henning, would you ...", "... go next, Tang?" (not "Henning's bet")
_VOCATIVE = re.compile(
    r"(?:^|[.?!,]\s*)([A-Z][\w-]+)\s*,|,\s*([A-Z][\w-]+)\s*[?.!]|,\s*([A-Z][\w-]+)\s*$"
)
# case-insensitive phrase only: the name after it must be capitalised ("my name is Kun Tang")
_INTRO = re.compile(r"\b(?i:my name is|i am|i'm|this is)\s+((?:[A-Z][\w'-]+\s?){1,3})")


@dataclass
class Evidence:
    excerpts: dict[str, list[str]]  # label -> its first runs, then its longest (no repeats)
    addressed: dict[str, list[str]]  # label -> what others said just before its first runs
    opening: str  # the first OPENING_SECONDS as a speaker-tagged passage
    links: dict[str, dict[str, int]] = field(default_factory=dict)  # N4: label -> word -> hits


def label_evidence(
    segments: Sequence[Segment],
    turns: Sequence[Turn],
    names: dict[str, str] | None = None,
    opening_seconds: float = OPENING_SECONDS,
    chapters: Sequence[dict] = (),
) -> Evidence:
    """What N2 shows the model about each voice. `names`: labels already named (shown by name
    in the opening); every other voice appears as its label, so nothing leaks."""
    names = names or {}
    labels = label_segments(segments, list(turns))
    runs: list[tuple[str, float, list[str]]] = []
    for seg, lab in zip(segments, labels, strict=True):
        if lab is None:
            continue
        if runs and runs[-1][0] == lab:
            runs[-1] = (lab, runs[-1][1] + seg.duration, runs[-1][2] + [seg.text])
        else:
            runs.append((lab, seg.duration, [seg.text]))
    excerpts: dict[str, list[str]] = {}
    addressed: dict[str, list[str]] = {}
    seen_runs: dict[str, int] = {}
    for i, (lab, _, texts) in enumerate(runs):
        n = seen_runs.get(lab, 0)
        seen_runs[lab] = n + 1
        if n < FIRST_RUNS:
            excerpts.setdefault(lab, []).append(" ".join(texts))
        if n < ADDRESSED_RUNS and i > 0 and runs[i - 1][0] != lab:
            addressed.setdefault(lab, []).append(" ".join(runs[i - 1][2]))
    for lab, _, texts in sorted(runs, key=lambda r: -r[1]):
        mine = excerpts.setdefault(lab, [])
        text = " ".join(texts)
        if text not in mine and len(mine) < FIRST_RUNS + LONGEST_RUNS:
            mine.append(text)
    window = [
        (seg, lab) for seg, lab in zip(segments, labels, strict=True) if seg.start < opening_seconds
    ]
    opening = render_passage(
        [seg for seg, _ in window], [names.get(lab, lab) if lab else None for _, lab in window]
    ).text
    return Evidence(excerpts, addressed, opening, _voice_links(segments, labels, runs, chapters))


def _voice_links(
    segments: Sequence[Segment],
    labels: Sequence[str | None],
    runs: Sequence[tuple[str, float, list[str]]],
    chapters: Sequence[dict],
) -> dict[str, dict[str, int]]:
    """N4 evidence from the whole episode, never sent to the model: capitalised words that tie
    a voice to a name. Three kinds: it introduces itself ("my name is Kun Tang"); someone says
    the word *to* it just before it speaks (a hand-off: "Henning, would you like to try?"); it holds
    CHAPTER_SHARE of a chapter whose title has the word ("KL Rahul on coming home ...")."""
    out: dict[str, dict[str, int]] = {}

    def add(label: str, words: Sequence[str]) -> None:
        got = out.setdefault(label, {})
        for w in words:
            got[w.lower()] = got.get(w.lower(), 0) + 1

    for i, (lab, _, texts) in enumerate(runs):
        text = " ".join(texts)
        for m in _INTRO.finditer(text):
            add(lab, _WORD.findall(m.group(1)))
        if i > 0 and runs[i - 1][0] != lab:
            tail = " ".join(" ".join(runs[i - 1][2]).split()[-HANDOFF_WORDS:])
            add(lab, [w for m in _VOCATIVE.finditer(tail) for w in m.groups() if w])
    for ch in chapters:
        start, end = ch.get("start", 0.0), ch.get("end") or float("inf")
        seconds: dict[str, float] = {}
        for seg, lab in zip(segments, labels, strict=True):
            if lab is not None and start <= seg.start < end:
                seconds[lab] = seconds.get(lab, 0.0) + seg.duration
        total = sum(seconds.values())
        for lab, sec in seconds.items():
            if total and sec / total >= CHAPTER_SHARE:
                add(lab, _WORD.findall(ch.get("title", "")))
    return out


# ---------------------------------------------------------------------- the speaker check

SUGGEST_PROMPT = """You help a person check who is speaking in a YouTube video. Some voices \
could not be named from the evidence. For each, give your best guess of who it most likely is \
and one short reason, so the person can listen and confirm. This is a suggestion for a human, \
never a fact.

Rules: only guess names of people that appear in the title, description, chapters or opening \
(never companies, brands or shows; never a name you only know from outside). Base each guess on \
what the voice says and what was said to it just before: a name it gives or is called by, the \
work, experience or topics it talks about matched to how the description introduces a person. \
How long a voice speaks, or its share of the talk, says nothing about who it is (a host can \
speak least, a guest most): never use it as a reason, and do not guess that a voice is the host \
or the guest because of it. The thumbnail-style title and the topic can point to the person \
they are about. If the lines do not point to anyone, give null. Also list every person the \
title, description and chapters name.

Give each guess a confidence from 0 to 1: 0.9 or more only when the lines leave little doubt \
(the voice introduces itself, is addressed by name, or tells that person's story); lower when \
it rests on the topic alone.

Answer with JSON only: {"people": ["<name>", ...], "voices": {"SPEAKER_xx": {"name": "<name>" \
or null, "reason": "<one short sentence>", "confidence": <0-1>}, ...}}"""


class Guess(NamedTuple):
    """The speaker check's guess for one voice. `in_metadata`: the name is in the title,
    description or chapters (not only in the opening lines)."""

    name: str
    reason: str
    confidence: float = 0.0
    in_metadata: bool = False


def suggest_names(
    labels: Sequence[LabelInfo],
    title: str,
    description: str,
    chapter_titles: Sequence[str],
    model: Callable[[str, str], dict],
    opening: str = "",
    taken: Sequence[str] = (),
) -> tuple[list[str], dict[str, Guess]]:
    """For the speaker check: (people the metadata names, label -> (guess, reason)). Every name
    must appear in the title, description, chapters or opening (_grounded); names already on
    another voice of the video aren't guessed again, and one guess names one voice."""
    prompt = build_naming_prompt(
        labels, title, description, chapter_titles, opening, show_share=False
    )
    if taken:
        prompt += "\n\nAlready named in this video (not these): " + ", ".join(taken)
    answer = model(SUGGEST_PROMPT, prompt)
    answer = answer if isinstance(answer, dict) else {}
    metadata = " ".join([title or "", (description or "")[:DESCRIPTION_CHARS], *chapter_titles])
    evidence = " ".join([metadata, opening])
    people: list[str] = []
    for name in answer.get("people") or []:
        name = name.strip() if isinstance(name, str) else ""
        if name and _grounded(name, metadata) and name not in people:
            people.append(name)
    voices = answer.get("voices") if isinstance(answer.get("voices"), dict) else {}
    guesses: dict[str, Guess] = {}
    used = {t.lower() for t in taken}
    wanted = {x.label for x in labels}
    for label, item in sorted(voices.items(), key=lambda kv: kv[0]):
        if label not in wanted or not isinstance(item, dict):
            continue
        name, reason = item.get("name"), item.get("reason")
        if not isinstance(name, str) or not name.strip() or is_role(name):
            continue
        name = name.strip()
        if name.lower() in used or not _grounded(name, evidence):
            continue
        used.add(name.lower())
        try:
            confidence = max(0.0, min(1.0, float(item.get("confidence") or 0.0)))
        except (TypeError, ValueError):
            confidence = 0.0
        guesses[label] = Guess(
            name, str(reason or "").strip()[:300], confidence, _grounded(name, metadata)
        )
    return people, guesses
