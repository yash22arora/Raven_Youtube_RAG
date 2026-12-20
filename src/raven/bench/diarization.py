"""Diarization benchmark: pyannote's turns against human-annotated episodes.

For each reference file whose video is diarized in the database, the raw turns and the smoothed
turns (merge_turns, the ones the rest of Raven reads) are scored with
raven.speakers.evaluate.score_diarization. Videos without a diarization are reported as skipped.
"""

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from raven.models import Diarization, Video
from raven.speakers.evaluate import COLLAR, DiarizationScore, score_diarization
from raven.speakers.reference import Reference, load_reference
from raven.speakers.turns import MERGE_GAP_SECONDS, Turn, merge_turns

SCORE_COLUMNS = (("DER", "der"), ("missed", "missed"), ("false_alarm", "false_alarm"))


@dataclass
class VideoResult:
    video_id: str
    title: str | None
    raw: DiarizationScore
    merged: DiarizationScore
    raw_turns: int
    merged_turns: int


@dataclass
class DiarizationBenchResult:
    config: dict[str, Any]
    videos: list[VideoResult] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # video ids without a diarization

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_references(directory: str | Path) -> list[Reference]:
    """Every *.json reference in the directory, sorted by file name."""
    return [load_reference(p) for p in sorted(Path(directory).glob("*.json"))]


def run_diarization_benchmark(
    session: Session, references: list[Reference], merge_gap: float = MERGE_GAP_SECONDS
) -> DiarizationBenchResult:
    result = DiarizationBenchResult(
        config={
            "merge_gap": merge_gap,
            "collar": COLLAR,
            "references": len(references),
            "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
        }
    )
    for ref in references:
        diarization = session.scalar(
            select(Diarization)
            .join(Video, Video.id == Diarization.video_id)
            .where(Video.youtube_video_id == ref.video_id)
        )
        if diarization is None:
            result.skipped.append(ref.video_id)
            continue
        raw = [Turn.from_dict(d) for d in diarization.turns]
        merged = merge_turns(raw, merge_gap)
        result.videos.append(
            VideoResult(
                video_id=ref.video_id,
                title=ref.title,
                raw=score_diarization(ref.turns, raw),
                merged=score_diarization(ref.turns, merged),
                raw_turns=len(raw),
                merged_turns=len(merged),
            )
        )
    return result


def _f(x: float) -> str:
    return f"{x:.3f}"


def _score_row(name: str, s: DiarizationScore, turns: int) -> str:
    return (
        f"{name:<14}{_f(s.der):>7}{_f(s.missed):>9}{_f(s.false_alarm):>13}"
        f"{_f(s.confusion):>11}{turns:>7}"
    )


def video_table(v: VideoResult, merge_gap: float) -> str:
    lines = [
        v.title or v.video_id,
        f"{'':<14}{'DER':>7}{'missed':>9}{'false_alarm':>13}{'confusion':>11}{'turns':>7}",
        _score_row("raw", v.raw, v.raw_turns),
        _score_row(f"merged({merge_gap:g}s)", v.merged, v.merged_turns),
        "",
        f"{'person':<22}{'label':<12}{'minutes':>8}{'coverage':>10}{'purity':>8}",
    ]
    for s in v.merged.speakers:
        lines.append(
            f"{s.name:<22}{s.label or '-':<12}{s.seconds / 60:>8.1f}"
            f"{_f(s.coverage):>10}{_f(s.purity):>8}"
        )
    return "\n".join(lines)


def render_text(result: DiarizationBenchResult) -> str:
    gap = result.config["merge_gap"]
    blocks = [video_table(v, gap) for v in result.videos]
    if result.skipped:
        blocks.append("skipped (not diarized): " + ", ".join(result.skipped))
    return "\n\n".join(blocks)


def render_markdown(result: DiarizationBenchResult) -> str:
    gap = result.config["merge_gap"]
    out = ["# Diarization benchmark", ""]
    out += [f"- {key}: {value}" for key, value in result.config.items()]
    for v in result.videos:
        out += ["", f"## {v.title or v.video_id} ({v.video_id})", ""]
        out += [
            "| turns | DER | missed | false_alarm | confusion | turns |",
            "|---|---|---|---|---|---|",
        ]
        for name, s, n in (
            ("raw", v.raw, v.raw_turns),
            (f"merged({gap:g}s)", v.merged, v.merged_turns),
        ):
            out.append(
                f"| {name} | {_f(s.der)} | {_f(s.missed)} | {_f(s.false_alarm)} | "
                f"{_f(s.confusion)} | {n} |"
            )
        out += [
            "",
            "Per person (merged turns):",
            "",
            "| person | label | minutes | coverage | purity |",
            "|---|---|---|---|---|",
        ]
        out += [
            f"| {s.name} | {s.label or '-'} | {s.seconds / 60:.1f} | {_f(s.coverage)} | "
            f"{_f(s.purity)} |"
            for s in v.merged.speakers
        ]
    if result.skipped:
        out += ["", "## Skipped (not diarized)", ""]
        out += [f"- {vid}" for vid in result.skipped]
    out += [
        "",
        "- DER = (missed + false alarm + confusion) / reference speech, outside the collar.",
        "- coverage: share of a person's speech given to their label; purity: share of that "
        "label's speech that really is them.",
        "",
    ]
    return "\n".join(out)


def write_report(result: DiarizationBenchResult, out_dir: str | Path) -> tuple[Path, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    md_path = out / f"{stamp}_diarization.md"
    json_path = out / f"{stamp}_diarization.json"
    md_path.write_text(render_markdown(result), encoding="utf-8")
    json_path.write_text(json.dumps(result.to_dict(), indent=2, ensure_ascii=False), "utf-8")
    return md_path, json_path
