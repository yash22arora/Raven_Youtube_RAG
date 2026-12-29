"""Question turns (step 2f): which hand-offs were questions, decided per turn, by anyone.

Rules propose, a model decides. Every hand-off (someone stops and others then talk for a
while) is a candidate. A candidate is labelled from what was said: by simple text rules
(free, used as the baseline and fallback) or by a small LLM reading a speaker-tagged passage
(raven.speakers.passages). The asker is always the diarized speaker of the turn; no model ever
picks who asked (docs/PLAN.md, attribution principle 1).

Kinds (docs/experiments/questions.md, gold in bench/diarization/*.json):
  qa         a question opening a topic or a new line of discussion
  follow_up  a short question continuing the current answer ("Why?", "Since when?")
  leading    a claim asking for agreement, answered with agreement
  challenge  a claim or pushback, answered with disagreement
  none       not a question (a reaction, a rhetorical "no?", a repair like "Sorry?")

Rules (the tests check each one):
  Q1. Candidates: a run (exchanges.speaker_runs) followed by other people who together talk
      for at least MIN_ANSWER_SECONDS before its speaker is back. Role voices are never
      candidates and end the answer.
  Q2. A short turn that reads like a question is kept, not absorbed as an interjection.
  Q3. rule_label: a question if the last two sentences hold a "?", start with a question word
      (English or Hinglish), hold a Hinglish question word, or the turn holds a prompt
      ("tell me", "explain", "batao"). Rules can't tell kinds apart: a question is "qa".
  Q4. llm_label: the model gets the passage around the turn and answers question / kind /
      confidence; an answer outside the schema is "not a question, unknown confidence".
  Q5. A run longer than MAX_QUESTION_SECONDS (exchanges R6, 45 s) is a question only if its
      last sentence reads like one (Q3 on that sentence alone: a monologue's "What is X? X
      is Y." answers itself). Without it the model calls the end of long answers
      "follow_up" whenever someone else then talks (Exp 3). Its confidence is no help there:
      0.85-0.95 on right and wrong answers alike, so it is stored but not used.
  Q6. exchanges_from_labels: every candidate labelled a question is an exchange, asked by the
      speaker of its run (anyone). Its answer is the following runs until the asker speaks
      again, cut short after a run that is itself a labelled question by someone else (that
      run hands the floor on and starts the next exchange).
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass

from raven.ingest.types import Segment
from raven.speakers.exchanges import MAX_QUESTION_SECONDS, Exchange, is_role, speaker_runs
from raven.speakers.passages import render_passage
from raven.speakers.turns import Turn, label_segments

MIN_ANSWER_SECONDS = 3.0
KINDS = ("qa", "follow_up", "leading", "challenge")
CLAIM_KINDS = {"leading", "challenge"}
CONTEXT_BEFORE_SECONDS = 30.0
CONTEXT_AFTER_SECONDS = 40.0

_HINGLISH = r"kya|kaise|kaisa|kaisi|kyun|kyu|kab|kahan|kaun|kitna|kitne|kitni|kis|kisko|kisne"
_OPENER = re.compile(
    r"^(what|why|how|when|where|who|which|whom|whose|do|does|did|is|are|was|were|am|can|could|"
    r"would|will|should|have|has|had|shall|may|might|isn't|aren't|don't|doesn't|didn't|"
    rf"wasn't|won't|wouldn't|can't|couldn't|{_HINGLISH})\b",
    re.IGNORECASE,
)
_HINGLISH_WORD = re.compile(rf"\b({_HINGLISH})\b", re.IGNORECASE)
_PROMPT = re.compile(
    r"\b(tell me|tell us|explain|walk me through|talk (to me )?about|describe|"
    r"paint (me )?a picture|batao|bataiye|bataye|samjhao)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Candidate:
    speaker: str
    start: float
    end: float
    answer_end: float
    answerers: tuple[str, ...]
    text: str  # what the speaker said in this run (captions)


@dataclass(frozen=True, slots=True)
class Label:
    question: bool
    kind: str  # one of KINDS, or "none"
    source: str  # "rules" | "llm"
    confidence: float | None = None


def _text_in(segments: Sequence[Segment], start: float, end: float) -> str:
    return " ".join(s.text for s in segments if start <= s.start + s.duration / 2 < end)


def _last_sentences(text: str, n: int = 2) -> list[str]:
    tail = " ".join(text.split()[-40:])
    parts = [p.strip(" -") for p in re.split(r"(?<=[.?!])\s+", tail) if p.strip(" -")]
    return parts[-n:]


def reads_like_question(text: str) -> bool:
    """Q3: the text signals of a question or a prompt in how a turn ends."""
    last = _last_sentences(text)
    return (
        any("?" in s for s in last)
        or any(_OPENER.match(s) for s in last)
        or any(_HINGLISH_WORD.search(s) for s in last)
        or bool(_PROMPT.search(" ".join(text.split()[-40:])))
    )


def find_candidates(
    turns: Sequence[Turn], segments: Sequence[Segment], cuts: Sequence[float] = ()
) -> list[Candidate]:
    """Q1-Q2: every hand-off that the others answer for a while, in time order. `cuts`:
    conversation cuts (exchanges R7), which no answer runs across."""
    runs = speaker_runs(
        turns,
        keep_short=lambda t: reads_like_question(_text_in(segments, t.start, t.end)),
        cuts=cuts,
    )
    out: list[Candidate] = []
    for i, run in enumerate(runs):
        if run is None or is_role(run.speaker):
            continue
        answered, answerers, end = 0.0, [], run.end
        j = i + 1
        while j < len(runs) and runs[j] is not None and runs[j].speaker != run.speaker:
            answered += runs[j].end - runs[j].start
            answerers.append(runs[j].speaker)
            end = runs[j].end
            j += 1
        if answered >= MIN_ANSWER_SECONDS:
            out.append(
                Candidate(
                    run.speaker,
                    run.start,
                    run.end,
                    end,
                    tuple(dict.fromkeys(answerers)),
                    _text_in(segments, run.start, run.end),
                )
            )
    return out


def rule_label(candidate: Candidate) -> Label:
    """Q3."""
    if reads_like_question(candidate.text):
        return Label(True, "qa", "rules")
    return Label(False, "none", "rules")


SYSTEM_PROMPT = """You label turns in podcast and interview transcripts.

You get a passage with speaker tags, and one turn to judge: a moment where a speaker stops and \
others then talk. Decide whether that turn handed the floor over with a question or prompt \
that the others then respond to. Anyone can ask: guests also question hosts.

Count as a question: a direct question, even if the captions lost its question mark; a prompt \
("Tell me about...", "Explain..."); a statement made to get the other person to respond to it \
("It says you only met your wife twice before marrying.").
Not a question: a reaction or comment the others just continue from; a rhetorical tag nobody \
answers ("right?", "no?"); a repair such as "Sorry?" or "Come again?" asking for a repeat; a \
question in the middle of the turn that the same speaker answers themselves.

Kinds, when it is a question:
- "qa": opens a topic or a new line of discussion.
- "follow_up": continues the current answer ("Why is that?", "Since when?").
- "leading": states a claim or framing and seeks agreement; the reply agrees.
- "challenge": states a claim or pushes back; the reply disagrees or corrects it.

Captions are automatic: a few words at the edges of a line can belong to the neighbouring \
speaker, and Hindi words may appear in Latin script (Hinglish).

Answer with JSON only: {"question": true or false, "kind": "qa" | "follow_up" | "leading" | \
"challenge" | "none", "confidence": a number from 0 to 1}"""


def _clock(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 60}:{s % 60:02d}"


def build_prompt(candidate: Candidate, segments: Sequence[Segment], turns: Sequence[Turn]) -> str:
    lo = candidate.start - CONTEXT_BEFORE_SECONDS
    hi = min(candidate.answer_end, candidate.end + CONTEXT_AFTER_SECONDS)
    window = [s for s in segments if lo <= s.start + s.duration / 2 < hi]
    passage = render_passage(window, label_segments(window, list(turns)))
    ending = " ".join(candidate.text.split()[-50:])
    return (
        f"Passage ({_clock(lo if lo > 0 else 0)} to {_clock(hi)}):\n{passage.text}\n\n"
        f"Turn to judge: {candidate.speaker}, {_clock(candidate.start)}-{_clock(candidate.end)}, "
        f'ending: "{ending}"\n'
        f"After it, {', '.join(candidate.answerers)} talk(s) until "
        f"{_clock(candidate.answer_end)}."
    )


def llm_label(
    candidate: Candidate,
    segments: Sequence[Segment],
    turns: Sequence[Turn],
    model: Callable[[str, str], dict],
) -> Label:
    """Q4."""
    answer = model(SYSTEM_PROMPT, build_prompt(candidate, segments, turns))
    question, kind, conf = answer.get("question"), answer.get("kind"), answer.get("confidence")
    confidence = float(conf) if isinstance(conf, int | float) else None
    long_turn = candidate.end - candidate.start > MAX_QUESTION_SECONDS
    last = _last_sentences(candidate.text, 1)
    if question is True and long_turn and not (last and reads_like_question(last[-1])):  # Q5
        return Label(False, "none", "llm", confidence)
    if question is True and kind in KINDS:
        return Label(True, kind, "llm", confidence)
    if question is False:
        return Label(False, "none", "llm", confidence)
    return Label(False, "none", "llm", None)


def exchanges_from_labels(labelled: Sequence[tuple[Candidate, Label]]) -> list[Exchange]:
    """Q6."""
    questions = sorted(((c, lab) for c, lab in labelled if lab.question), key=lambda x: x[0].start)
    out: list[Exchange] = []
    for i, (c, lab) in enumerate(questions):
        end, answerers = c.answer_end, c.answerers
        for nxt, _ in questions[i + 1 :]:
            if nxt.start >= c.answer_end:
                break
            if nxt.speaker != c.speaker and nxt.start >= c.end:
                end = nxt.end
                cut = answerers.index(nxt.speaker) + 1 if nxt.speaker in answerers else None
                answerers = answerers[:cut] if cut else answerers
                break
        out.append(
            Exchange(
                c.start,
                end,
                c.start,
                c.end,
                c.speaker,
                answerers,
                lab.kind,
                lab.source,
                lab.confidence,
            )
        )
    return out


@dataclass
class QuestionScore:
    tp: int = 0
    fp: int = 0
    fn: int = 0
    kind_correct: int = 0  # among true positives with a gold kind
    kind_total: int = 0
    claim_correct: int = 0  # same, with leading/challenge as one "claim" class

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 0.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0

    def add(self, other: "QuestionScore") -> None:
        for k in ("tp", "fp", "fn", "kind_correct", "kind_total", "claim_correct"):
            setattr(self, k, getattr(self, k) + getattr(other, k))

    def as_dict(self) -> dict:
        d = asdict(self)
        d.update(precision=self.precision, recall=self.recall, f1=self.f1)
        return d


def score_labels(
    labelled: Sequence[tuple[Candidate, Label]],
    gold_turns: Sequence[dict],
    match_seconds: float = 2.0,
    skip_low: bool = False,
) -> QuestionScore:
    """Precision / recall of question turns against gold (reference JSON turns).

    Gold candidates are the reference turns followed by a different person (no role voice on
    either side). A gold turn matches a candidate of the same speaker whose run ends within
    `match_seconds` of it; gold questions with no labelled match are missed. `skip_low` leaves
    out gold turns marked `"question_confidence": "low"` (counted neither way).
    """
    score = QuestionScore()
    turns = sorted(gold_turns, key=lambda t: t["start"])
    for i, t in enumerate(turns):
        nxt = turns[i + 1] if i + 1 < len(turns) else None
        if (
            nxt is None
            or nxt["label"] == t["label"]
            or is_role(t["label"])
            or is_role(nxt["label"])
        ):
            continue
        if skip_low and t.get("question_confidence") == "low":
            continue
        gold_q = bool(t.get("question"))
        hits = [
            lab
            for c, lab in labelled
            if c.speaker == t["label"] and abs(c.end - t["end"]) <= match_seconds and lab.question
        ]
        if gold_q and hits:
            score.tp += 1
            gold_kind = t.get("question_kind")
            if gold_kind in KINDS:
                score.kind_total += 1
                score.kind_correct += hits[0].kind == gold_kind
                score.claim_correct += (hits[0].kind in CLAIM_KINDS) == (gold_kind in CLAIM_KINDS)
        elif gold_q:
            score.fn += 1
        elif hits:
            score.fp += 1
    return score
