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


def test_score_exchanges_end_to_end_separates_wrong_from_unknown_askers():
    from raven.bench.question_turns import score_exchanges

    gold = [
        {"start": 0, "end": 5, "label": N, "question": True},
        {"start": 5, "end": 60, "label": G},
        {"start": 60, "end": 64, "label": G, "question": True},  # guest asks host
        {"start": 64, "end": 90, "label": N},
        {"start": 90, "end": 95, "label": N, "question": True},
        {"start": 95, "end": 120, "label": G},
    ]
    exchanges = [
        (0.5, 5.8, N),  # right
        (60.2, 64.4, N),  # wrong asker (the host rules' mistake on guest questions)
        (90.0, 95.0, "SPEAKER_03"),  # found, asker not named: unknown, not wrong
        (30.0, 33.0, N),  # no gold question there
    ]
    s = score_exchanges(exchanges, gold)
    assert (s.found, s.gold, s.exchanges) == (3, 3, 4)
    assert (s.asker_right, s.asker_wrong, s.asker_unknown) == (1, 1, 1)
    assert s.as_dict()["correct_recall"] == 1 / 3


def test_score_exchanges_lists_the_errors():
    from raven.bench.question_turns import score_exchanges

    gold = [
        {"start": 0, "end": 5, "label": N, "question": True},
        {"start": 60, "end": 64, "label": G, "question": True},
        {"start": 90, "end": 95, "label": N, "question": True},
    ]
    s = score_exchanges([(60.0, 64.0, N), (90.0, 95.0, "SPEAKER_02")], gold)
    assert [e[0] for e in s.errors] == ["missed", "wrong", "unknown"]
    assert "errors" not in s.as_dict()


def test_score_exchanges_picks_the_best_matching_exchange_not_the_first():
    # pyannote's turns give several exchanges near one gold question; the one whose question span
    # overlaps the gold question most is the match (Exp 5: first-fit matched a neighbour's
    # exchange that merely ended within 3 s, and counted a wrong asker).
    from raven.bench.question_turns import score_exchanges

    gold = [{"start": 909, "end": 910, "label": N, "question": True}]
    exchanges = [(887.0, 907.0, G), (908.0, 909.5, N), (910.0, 917.0, N)]
    s = score_exchanges(exchanges, gold)
    assert (s.asker_right, s.asker_wrong) == (1, 0)


def test_a_neighbouring_question_is_not_a_match():
    from raven.bench.question_turns import score_exchanges

    gold = [{"start": 2313.1, "end": 2326.9, "label": N, "question": True}]
    # Nikesh's 2 s reply right after Nikhil's question, labelled a follow-up: a separate
    # (extra) exchange, not Nikhil's question with the wrong asker
    s = score_exchanges([(2327.1, 2329.5, G)], gold)
    assert (s.found, s.asker_wrong) == (0, 0)
