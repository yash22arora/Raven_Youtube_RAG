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
from raven.speakers.questions import (
    QuestionScore,
    find_candidates,
    llm_label,
    rule_label,
    score_labels,
)
from raven.speakers.reference import load_reference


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
        segments = clean_segments(load_segments(transcripts_dir / f"{ref.video_id}.json"))
        candidates = find_candidates(ref.turns, segments)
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
