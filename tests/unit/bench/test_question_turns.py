import json

from raven.bench.question_turns import evaluate_question_turns, render_markdown

N, G = "Nikhil Kamath", "Nikesh Arora"


def test_evaluates_rules_against_reference_questions(tmp_path):
    ref = {
        "video_id": "vid",
        "turns": [
            {"start": 0, "end": 4, "label": N, "question": True, "question_kind": "qa"},
            {"start": 4, "end": 30, "label": G},
            {"start": 30, "end": 34, "label": N},
            {"start": 34, "end": 60, "label": G},
        ],
    }
    (tmp_path / "vid.json").write_text(json.dumps(ref))
    raw = tmp_path / "raw"
    raw.mkdir()
    segs = [
        {"text": "Why did you leave? >> Money.", "start": 0, "duration": 8},
        {"text": "and more", "start": 8, "duration": 22},
        {"text": "Nice.", "start": 30, "duration": 4},
        {"text": "thanks", "start": 34, "duration": 26},
    ]
    (raw / "vid.json").write_text(json.dumps({"segments": segs}))

    ev = evaluate_question_turns([tmp_path / "vid.json"], raw, "rules")

    total = ev.total()
    assert (total.tp, total.fp, total.fn) == (1, 0, 0)
    assert "| vid |" in render_markdown(ev)


def test_cli_rules_run_writes_a_report(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from raven.cli import app

    ref = {
        "video_id": "vid",
        "turns": [
            {"start": 0, "end": 4, "label": N, "question": True},
            {"start": 4, "end": 30, "label": G},
        ],
    }
    (tmp_path / "refs").mkdir()
    (tmp_path / "refs" / "vid.json").write_text(json.dumps(ref))
    (tmp_path / "raw").mkdir()
    segs = [{"text": "Why?", "start": 0, "duration": 4}, {"text": "x", "start": 4, "duration": 26}]
    (tmp_path / "raw" / "vid.json").write_text(json.dumps({"segments": segs}))
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(
        app, ["speakers", "eval-questions", "--references", "refs", "--transcripts", "raw"]
    )

    assert result.exit_code == 0, result.output
    assert "| **all** | 1 | 1.00 | 1.00 | 1.00 |" in result.output
    assert list((tmp_path / "bench" / "results").glob("*_questions_rules.md"))
