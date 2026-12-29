"""Diarization benchmark against real Postgres: raven/bench/diarization.py and the CLI."""

import json
from contextlib import contextmanager

import pytest
from typer.testing import CliRunner

from raven import cli
from raven.bench.diarization import load_references, run_diarization_benchmark
from raven.models import Diarization
from raven.speakers.reference import Reference
from raven.speakers.turns import Turn
from tests.integration.test_speakers_pipeline import transcribed

pytestmark = pytest.mark.integration

# pyannote cuts SPEAKER_00's turn at a 0.6 s breath (inside the 1.0 s merge gap); the reference
# has it as one turn: raw turns miss that breath, merged turns do not.
RAW_TURNS = [
    Turn(0.0, 10.0, "SPEAKER_00"),
    Turn(10.6, 20.0, "SPEAKER_00"),
    Turn(20.0, 30.0, "SPEAKER_01"),
]
REFERENCE = [Turn(0.0, 20.0, "Nikhil"), Turn(20.0, 30.0, "Guest")]


def diarize(session, youtube_id, turns=RAW_TURNS):
    video = transcribed(session, youtube_id)
    session.add(Diarization(video_id=video.id, model="m", turns=[t.to_dict() for t in turns]))
    session.flush()


def test_merged_turns_score_better_than_raw(db_session):
    diarize(db_session, "a")

    result = run_diarization_benchmark(db_session, [Reference("a", REFERENCE, "Ep")], 1.0)

    (v,) = result.videos
    assert (v.raw_turns, v.merged_turns) == (3, 2)
    assert v.raw.missed == pytest.approx(0.6 / 30, abs=1e-3)
    assert v.merged.der == pytest.approx(0, abs=1e-9)
    assert v.merged.mapping == {"SPEAKER_00": "Nikhil", "SPEAKER_01": "Guest"}
    assert [(s.name, s.label) for s in v.merged.speakers] == [
        ("Nikhil", "SPEAKER_00"),
        ("Guest", "SPEAKER_01"),
    ]


def test_videos_without_a_diarization_are_skipped(db_session):
    diarize(db_session, "a")
    transcribed(db_session, "undiarized")

    result = run_diarization_benchmark(
        db_session,
        [
            Reference("a", REFERENCE),
            Reference("undiarized", REFERENCE),
            Reference("unknown", REFERENCE),
        ],
    )

    assert [v.video_id for v in result.videos] == ["a"]
    assert result.skipped == ["undiarized", "unknown"]


def test_load_references_reads_every_json_sorted(tmp_path):
    for name in ("b", "a"):
        (tmp_path / f"{name}.json").write_text(
            json.dumps({"video_id": name, "turns": [{"start": 0, "end": 1, "label": "X"}]})
        )
    (tmp_path / "notes.txt").write_text("ignored")

    assert [r.video_id for r in load_references(tmp_path)] == ["a", "b"]


def test_cli_prints_tables_and_writes_reports(db_session, tmp_path, monkeypatch):
    diarize(db_session, "a")
    transcribed(db_session, "undiarized")
    refs = tmp_path / "refs"
    refs.mkdir()
    for vid in ("a", "undiarized"):
        (refs / f"{vid}.json").write_text(
            json.dumps(
                {
                    "video_id": vid,
                    "title": "Ep " + vid,
                    "turns": [t.to_dict() for t in REFERENCE],
                }
            )
        )

    @contextmanager
    def fake_session():
        yield db_session

    monkeypatch.setattr(cli, "open_session", fake_session)
    out = tmp_path / "out"

    result = CliRunner().invoke(
        cli.app, ["bench", "diarization", "--reference-dir", str(refs), "--out", str(out)]
    )

    assert result.exit_code == 0, result.output
    assert "Ep a" in result.output
    assert "DER" in result.output and "false_alarm" in result.output
    assert "raw" in result.output and "merged(1s)" in result.output
    assert "Nikhil" in result.output and "SPEAKER_00" in result.output
    assert "skipped (not diarized): undiarized" in result.output
    (md,) = out.glob("*_diarization.md")
    (js,) = out.glob("*_diarization.json")
    assert "# Diarization benchmark" in md.read_text()
    assert json.loads(js.read_text())["skipped"] == ["undiarized"]


def test_cli_without_references_fails(tmp_path):
    result = CliRunner().invoke(cli.app, ["bench", "diarization", "--reference-dir", str(tmp_path)])
    assert result.exit_code == 1
    assert "no reference files" in result.output
