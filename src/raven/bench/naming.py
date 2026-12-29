"""Evaluate automatic naming (step 2f+) leave-one-episode-out, from `speakers export-turns`.

For each exported episode with verified names: voice profiles are built from the OTHER episodes'
verified voices only, the episode is named with N1-N3 (raven.speakers.naming) as if no one had
named it, and the result is scored against its verified names by speaking time. Needs no
database: the exports (data/turns) and transcripts (data/raw).
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from raven.ingest.clean import clean_segments
from raven.ingest.types import load_segments
from raven.speakers.naming import (
    LabelInfo,
    NamingScore,
    Proposal,
    build_profiles,
    label_evidence,
    propose_names,
    score_naming,
)
from raven.speakers.turns import Turn, merge_turns


@dataclass
class NamingEpisode:
    video_id: str
    proposals: dict[str, Proposal]
    score: NamingScore


@dataclass
class NamingEval:
    episodes: list[NamingEpisode] = field(default_factory=list)

    def total(self) -> NamingScore:
        s = NamingScore()
        for e in self.episodes:
            s.add(e.score)
        return s


def evaluate_naming(
    exports: Sequence[Path],
    transcripts_dir: Path,
    model: Callable[[str, str], dict] | None = None,
) -> NamingEval:
    data = [json.loads(p.read_text(encoding="utf-8")) for p in exports]
    result = NamingEval()
    for i, d in enumerate(data):
        truth = {
            s["label"]: s["name"]
            for s in d["speakers"]
            if s["name"] and s["attribution"] == "verified"
        }
        if not truth:
            continue
        samples = [
            (s["name"], s["embedding"])
            for j, other in enumerate(data)
            if j != i
            for s in other["speakers"]
            if s["name"] and s["attribution"] == "verified" and s["embedding"]
        ]
        raw_turns = merge_turns([Turn.from_dict(t) for t in d["turns_raw"]])
        transcript = transcripts_dir / f"{d['video_id']}.json"
        segments = clean_segments(load_segments(transcript))
        meta = json.loads(transcript.read_text(encoding="utf-8"))
        chapter_rows = d.get("chapters") or meta.get("chapters") or []
        # every voice as its label: no names leak
        ev = label_evidence(segments, raw_turns, chapters=chapter_rows)
        labels = [
            LabelInfo(
                s["label"],
                s["speaking_seconds"],
                s["embedding"],
                ev.excerpts.get(s["label"], []),
                ev.addressed.get(s["label"], []),
            )
            for s in d["speakers"]
        ]
        chapters = [c.get("title", "") for c in chapter_rows]
        proposals = propose_names(
            labels,
            build_profiles(samples),
            meta.get("title") or d.get("title") or "",
            meta.get("description") or "",
            chapters,
            model,
            ev.opening,
            ev.links,
        )
        seconds = {s["label"]: s["speaking_seconds"] for s in d["speakers"]}
        result.episodes.append(
            NamingEpisode(d["video_id"], proposals, score_naming(proposals, truth, seconds))
        )
    return result


def render_markdown(ev: NamingEval, cost_line: str = "") -> str:
    lines = [
        "# Automatic naming, leave-one-episode-out",
        "",
        "| episode | named right | wrong | unnamed | wrong labels | to check: right / wrong |",
        "|---|---|---|---|---|---|",
    ]
    for e in [*ev.episodes, None]:
        name, s = ("**all**", ev.total()) if e is None else (e.video_id, e.score)
        d = s.as_dict()
        lines.append(
            f"| {name} | {d['right']:.0%} | {d['wrong']:.0%} | {d['unnamed']:.0%} | "
            f"{d['wrong_labels']} | {d['to_check_right']} / {d['to_check_wrong']} |"
        )
    for e in ev.episodes:
        lines.append(f"\n## {e.video_id}\n")
        for label, p in sorted(e.proposals.items()):
            check = "" if p.linked else ", to check: no line ties it to this voice"
            lines.append(f"- {label}: {p.name} ({p.method}, {p.confidence:.2f}{check})")
        for label, truth, got, method in e.score.wrong_labels:
            lines.append(f"- WRONG {label}: is {truth}, named {got} ({method})")
    if cost_line:
        lines += ["", cost_line]
    return "\n".join(lines) + "\n"
