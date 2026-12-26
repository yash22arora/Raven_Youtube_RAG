"""Evaluate question-turn labelling (step 2f) on the human-annotated episodes.

Uses the human reference turns (bench/diarization/*.json), not pyannote's, so it measures the
question decision alone; and the exported transcripts (data/raw/<video_id>.json) for the words.
Needs no database. Labelers: "rules" (free) or "llm" (a small OpenAI model, cached on disk).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from raven.ingest.clean import clean_segments
from raven.ingest.types import load_segments
from raven.speakers.exchanges import conversation_cuts
from raven.speakers.questions import (
    QuestionScore,
    find_candidates,
    llm_label,
    rule_label,
    score_labels,
)
from raven.speakers.reference import load_reference


def _chapters(transcript: Path) -> list[dict]:
    """The exported chapters (any source), else the ones written in the description."""
    import json

    from raven.ingest.chapters import parse_chapters

    data = json.loads(transcript.read_text(encoding="utf-8"))
    if data.get("chapters"):
        return data["chapters"]
    duration = float(data.get("duration_seconds") or 0)
    return [c.to_dict() for c in parse_chapters(data.get("description"), duration)]


@dataclass
class EpisodeResult:
    video_id: str
    title: str | None
    candidates: int
    all_gold: QuestionScore
    confident_gold: QuestionScore  # gold without question_confidence == "low"


@dataclass
class QuestionEval:
    labeler: str
    episodes: list[EpisodeResult] = field(default_factory=list)

    def total(self, which: str = "all_gold") -> QuestionScore:
        s = QuestionScore()
        for e in self.episodes:
            s.add(getattr(e, which))
        return s


def evaluate_question_turns(
    reference_paths: Sequence[Path],
    transcripts_dir: Path,
    labeler: str = "rules",
    model: Callable[[str, str], dict] | None = None,
) -> QuestionEval:
    import json

    result = QuestionEval(labeler)
    for path in reference_paths:
        ref = load_reference(path)
        raw_turns = json.loads(Path(path).read_text(encoding="utf-8"))["turns"]
        transcript = transcripts_dir / f"{ref.video_id}.json"
        segments = clean_segments(load_segments(transcript))
        cuts = conversation_cuts(_chapters(transcript), ref.turns)
        candidates = find_candidates(ref.turns, segments, cuts)
        if labeler == "llm":
            assert model is not None
            labelled = [(c, llm_label(c, segments, ref.turns, model)) for c in candidates]
        else:
            labelled = [(c, rule_label(c)) for c in candidates]
        result.episodes.append(
            EpisodeResult(
                ref.video_id,
                ref.title,
                len(candidates),
                score_labels(labelled, raw_turns),
                score_labels(labelled, raw_turns, skip_low=True),
            )
        )
    return result


def render_markdown(ev: QuestionEval, cost_line: str = "") -> str:
    lines = [
        f"# Question turns: {ev.labeler}",
        "",
        "| episode | candidates | P | R | F1 | kind acc | claim/open acc | F1 (confident gold) |",
        "|---|---|---|---|---|---|---|---|",
    ]

    def row(name, n, s, c):
        kind = f"{s.kind_correct / s.kind_total:.2f}" if s.kind_total else "-"
        claim = f"{s.claim_correct / s.kind_total:.2f}" if s.kind_total else "-"
        return (
            f"| {name} | {n} | {s.precision:.2f} | {s.recall:.2f} | {s.f1:.2f} | {kind} | "
            f"{claim} | {c.f1:.2f} |"
        )

    for e in ev.episodes:
        lines.append(row(e.video_id, e.candidates, e.all_gold, e.confident_gold))
    n = sum(e.candidates for e in ev.episodes)
    lines.append(row("**all**", n, ev.total("all_gold"), ev.total("confident_gold")))
    if cost_line:
        lines += ["", cost_line]
    return "\n".join(lines) + "\n"


@dataclass
class ExchangeScore:
    """Stored exchanges (pyannote turns + names) against the gold question turns, end to end."""

    gold: int = 0  # gold question turns
    exchanges: int = 0
    found: int = 0  # gold questions matched by an exchange's question span
    asker_right: int = 0
    asker_wrong: int = 0  # named, but not the person who asked
    asker_unknown: int = 0  # the voice is not named (SPEAKER_xx): unknown, not wrong
    # (outcome, gold start, gold end, gold asker, exchange asker or "") for wrong/unknown/missed
    errors: list = field(default_factory=list, repr=False)

    def add(self, o: "ExchangeScore") -> None:
        for k in vars(self):
            setattr(self, k, getattr(self, k) + getattr(o, k))

    def as_dict(self) -> dict:
        d = {k: v for k, v in vars(self).items() if k != "errors"}
        d["precision"] = self.found / self.exchanges if self.exchanges else 0.0
        d["recall"] = self.found / self.gold if self.gold else 0.0
        d["asker_accuracy"] = self.asker_right / self.found if self.found else 0.0
        d["correct_recall"] = self.asker_right / self.gold if self.gold else 0.0
        return d


def score_exchanges(
    exchanges: Sequence[tuple[float, float, str]],
    gold_turns: Sequence[dict],
    tolerance: float = 3.0,
    touch: float = 0.0,
) -> ExchangeScore:
    """Match each gold question turn to at most one exchange (question_start, question_end,
    asker). Eligible: the question spans overlap (by more than -`touch` seconds) and either
    overlap by at least 1 s or end within `tolerance`. Among the eligible, the most overlap
    wins, then the nearest end. An asker of "unknown" or an unnamed SPEAKER_xx is unknown."""
    gold = sorted((t for t in gold_turns if t.get("question")), key=lambda t: t["start"])
    score = ExchangeScore(gold=len(gold), exchanges=len(exchanges))
    used: set[int] = set()
    for g in gold:
        best, best_key = None, None
        for i, (qs, qe, _) in enumerate(exchanges):
            if i in used:
                continue
            overlap = min(qe, g["end"]) - max(qs, g["start"])
            gap = abs(qe - g["end"])
            if overlap <= -touch:
                continue  # a neighbouring question, not this one (Exp 5 review)
            if overlap >= 1.0 or gap <= tolerance:
                key = (max(overlap, 0.0), -gap)
                if best_key is None or key > best_key:
                    best, best_key = i, key
        if best is None:
            score.errors.append(("missed", g["start"], g["end"], g["label"], ""))
            continue
        used.add(best)
        score.found += 1
        asker = exchanges[best][2]
        if asker == g["label"]:
            score.asker_right += 1
        elif asker.startswith("SPEAKER_") or asker == "unknown":
            score.asker_unknown += 1
            score.errors.append(("unknown", g["start"], g["end"], g["label"], asker))
        else:
            score.asker_wrong += 1
            score.errors.append(("wrong", g["start"], g["end"], g["label"], asker))
    return score
