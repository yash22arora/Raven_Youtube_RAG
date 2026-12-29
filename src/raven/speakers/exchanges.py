"""Conversation structure: who asked what, and who answered. Keyed by TIME, not by chunk.

An exchange is a question by the host and the answer that follows it:

    Exchange(start=120.0, end=171.5, question_start=120.0, question_end=124.2,
             asker="Nikhil Kamath", answerers=("Nikesh Arora",), kind="qa")

Exchanges are rebuilt from the (merged, named) speaker turns whenever diarization or names
change; nothing points at chunk ids, so re-chunking never breaks them (docs/PLAN.md, 2e). The
same run logic is used by the turns_v1 chunker.

Rules (the tests check each one):

  R1. Role voices (a narrator: any name containing "narrator", any case) are not people: their
      turns are dropped and end any exchange in progress.
  R2. Interjections: a turn of at most INTERJECTION_SECONDS by someone else, between two turns
      of the same speaker, is absorbed into that speaker's talk ("Hm.", "Right.").
  R2b. Overlapped speech: a turn of at most NESTED_SECONDS lying entirely inside another
      speaker's turn (a laugh, a "hmm" over someone still talking) starts no run. Otherwise
      the listener's run would begin inside the speaker's question and take its words.
  R3. Runs: consecutive turns of the same speaker are one run.
  R4. Host: a speaker whose name appears in one of the `preferred` names (the channel name, e.g.
      "Nikhil Kamath" in "Nikhil Kamath Clips"). Otherwise the speaker who most often hands the
      floor over: their run is followed by someone else talking for at least HANDOFF_MIN_SECONDS
      and at least twice as long. Hosts ask, guests answer at length. (Most runs fails when
      pyannote cuts a long answer at every "right, right"; shortest runs fails on a guest cut into
      tiny fragments.) Ties go to more runs, then who spoke first. A caller can pass the host.
  R5. A host run of at most MAX_QUESTION_SECONDS followed by someone else's run starts an
      exchange. Its answer is every following run until the host's next run or a role voice.
  R6. A longer host run is not a question (the host is explaining): it starts no exchange.
  R7. Conversation cuts: in a compilation, a chapter start where the people change (someone
      speaks only before it and someone else only after it, at least CUT_MIN_SECONDS each) is
      a hard stop like a role voice. Runs, exchanges and question candidates never cross it,
      and a turn across it is split there. Chapters with the same people on both sides (an
      interview's topic chapters) are not cuts: an answer can run across them.
"""

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from raven.speakers.turns import Turn

INTERJECTION_SECONDS = 1.5
CUT_MIN_SECONDS = 5.0
NESTED_SECONDS = 3.0
HANDOFF_MIN_SECONDS = 10.0
MAX_QUESTION_SECONDS = 45.0
_ROLE = re.compile(r"narrator", re.IGNORECASE)


def is_role(name: str) -> bool:
    """A role voice (narrator), not a person: no voice profile, never an asker or answerer (R1)."""
    return bool(_ROLE.search(name))


@dataclass(frozen=True, slots=True)
class Run:
    start: float
    end: float
    speaker: str


@dataclass(frozen=True, slots=True)
class Exchange:
    start: float
    end: float
    question_start: float
    question_end: float
    asker: str
    answerers: tuple[str, ...]
    kind: str = "qa"
    source: str = "host"  # how the question was decided: host (R4-R6), rules or llm (2f)
    confidence: float | None = None


def _segments(turns: Iterable[Turn], cuts: Sequence[float] = ()) -> list[Turn | None]:
    """Sorted turns, with each role voice and each cut as None (a hard stop) (R1, R7)."""
    cuts = sorted(cuts)
    pieces: list[Turn] = []
    for t in sorted(turns, key=lambda t: (t.start, t.end)):
        start = t.start
        for c in cuts:
            if start < c < t.end:
                pieces.append(Turn(start, c, t.label))
                start = c
        pieces.append(Turn(start, t.end, t.label))
    out: list[Turn | None] = []
    k = 0
    for t in pieces:
        while k < len(cuts) and t.start >= cuts[k]:
            out.append(None)
            k += 1
        out.append(None if is_role(t.label) else t)
    return out


def conversation_cuts(chapters: Sequence[dict] | None, turns: Sequence[Turn]) -> list[float]:
    """Chapter starts where the people change (R7); [] without chapters."""
    if not chapters:
        return []
    chs = sorted(chapters, key=lambda c: c["start"])

    def people(start: float, end: float) -> set[str]:
        secs: dict[str, float] = {}
        for t in turns:
            if is_role(t.label):
                continue
            o = min(end, t.end) - max(start, t.start)
            if o > 0:
                secs[t.label] = secs.get(t.label, 0.0) + o
        return {p for p, s in secs.items() if s >= CUT_MIN_SECONDS}

    cuts: list[float] = []
    for prev, cur in zip(chs, chs[1:], strict=False):
        before = people(prev["start"], cur["start"])
        after = people(cur["start"], cur.get("end") or cur["start"])
        if before - after and after - before:
            cuts.append(float(cur["start"]))
    return cuts


def speaker_runs(
    turns: Iterable[Turn],
    interjection: float = INTERJECTION_SECONDS,
    keep_short: Callable[[Turn], bool] | None = None,
    cuts: Sequence[float] = (),
) -> list[Run | None]:
    """Runs of one speaker (R2-R3); None marks a role voice between runs (R1).

    `keep_short(turn)`: True keeps a short turn that R2 would absorb, e.g. "Why?" read from the
    captions (raven.speakers.questions); without it R2 goes by time alone.
    """
    turns = list(turns)
    # R2b: drop short turns that lie inside another speaker's turn (overlapped speech).
    turns = [
        t
        for t in turns
        if t.end - t.start > NESTED_SECONDS
        or not any(
            o.label != t.label and o.start <= t.start and t.end <= o.end and o is not t
            for o in turns
        )
    ]
    items = _segments(turns, cuts)
    # R2: drop short turns sandwiched between two turns of one other speaker.
    kept: list[Turn | None] = []
    for i, t in enumerate(items):
        if (
            t is not None
            and t.end - t.start <= interjection
            and not (keep_short is not None and keep_short(t))
        ):
            prev = kept[-1] if kept else None
            nxt = items[i + 1] if i + 1 < len(items) else None
            if prev is not None and nxt is not None and prev.label == nxt.label != t.label:
                continue
        kept.append(t)
    runs: list[Run | None] = []
    for t in kept:
        if t is None:
            if runs and runs[-1] is not None:
                runs.append(None)
            continue
        last = runs[-1] if runs else None
        if last is not None and last.speaker == t.label:
            runs[-1] = Run(last.start, max(last.end, t.end), last.speaker)
        else:
            runs.append(Run(t.start, t.end, t.label))
    return runs


def pick_host(runs: Sequence[Run | None], preferred: Sequence[str] = ()) -> str | None:
    """Who is hosting: the channel's own person if present, else who hands over most (R4)."""
    people = [r for r in runs if r is not None]
    if not people:
        return None
    speakers = list(dict.fromkeys(r.speaker for r in people))
    for name in preferred:
        for sp in speakers:
            if len(sp.split()) >= 2 and sp.lower() in name.lower():
                return sp
    handoffs = dict.fromkeys(speakers, 0)
    for a, b in zip(runs, runs[1:], strict=False):
        if a is None or b is None or a.speaker == b.speaker:
            continue
        asked, answered = a.end - a.start, b.end - b.start
        if answered >= HANDOFF_MIN_SECONDS and answered >= 2 * asked:
            handoffs[a.speaker] += 1
    counts = {sp: sum(r.speaker == sp for r in people) for sp in speakers}
    order = {sp: i for i, sp in enumerate(speakers)}
    return min(speakers, key=lambda sp: (-handoffs[sp], -counts[sp], order[sp]))


def find_exchanges(
    turns: Iterable[Turn],
    host: str | None = None,
    preferred: Sequence[str] = (),
    max_question: float = MAX_QUESTION_SECONDS,
    interjection: float = INTERJECTION_SECONDS,
    cuts: Sequence[float] = (),
) -> list[Exchange]:
    """Question + answer exchanges in time order (R1-R7)."""
    runs = speaker_runs(turns, interjection, cuts=cuts)
    host = host or pick_host(runs, preferred)
    if host is None:
        return []
    exchanges: list[Exchange] = []
    i = 0
    while i < len(runs):
        q = runs[i]
        nxt = runs[i + 1] if i + 1 < len(runs) else None
        if (
            q is None
            or q.speaker != host
            or q.end - q.start > max_question  # R6
            or nxt is None
            or nxt.speaker == host
        ):
            i += 1
            continue
        answer: list[Run] = []  # R5
        j = i + 1
        while j < len(runs) and runs[j] is not None and runs[j].speaker != host:
            answer.append(runs[j])
            j += 1
        answerers = tuple(dict.fromkeys(r.speaker for r in answer))
        exchanges.append(Exchange(q.start, answer[-1].end, q.start, q.end, host, answerers))
        i = j
    return exchanges
