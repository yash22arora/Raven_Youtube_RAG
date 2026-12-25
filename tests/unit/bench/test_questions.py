import json
from pathlib import Path

import pytest

from raven.bench.metrics import GoldSpan
from raven.bench.questions import QuestionFileError, load_questions


def good(**over) -> dict:
    row = {
        "id": "q01",
        "question": "What is the PE?",
        "answer": "30",
        "type": "number",
        "gold": [{"video_id": "abc", "start": 10, "end": 40.5}],
    }
    row.update(over)
    return row


def write(tmp_path: Path, *rows: object) -> Path:
    path = tmp_path / "q.jsonl"
    path.write_text(
        "\n".join(r if isinstance(r, str) else json.dumps(r) for r in rows), encoding="utf-8"
    )
    return path


def test_valid_file_with_comments_and_blank_lines(tmp_path):
    path = write(tmp_path, "// header", "", good(notes="n"), "  ", good(id="q02"))
    qs = load_questions(path)
    assert [q.id for q in qs] == ["q01", "q02"]
    assert qs[0].gold == [GoldSpan("abc", 10.0, 40.5)]
    assert qs[0].notes == "n"
    assert qs[1].notes == ""


def test_only_comments_gives_empty_list(tmp_path):
    assert load_questions(write(tmp_path, "// nothing yet")) == []


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ("{not json", "line 2: invalid JSON"),
        ([1, 2], "line 2: expected a JSON object"),
        ({k: v for k, v in good().items() if k != "answer"}, "line 2: missing required field"),
        (good(type="trivia"), "line 2: unknown type 'trivia'"),
        (good(id="q00"), "line 2: duplicate id 'q00'"),
        (good(gold=[]), "line 2: 'gold' must be a non-empty list"),
        (good(gold=[{"video_id": "a", "start": 1}]), "missing 'end'"),
        (good(gold=[{"video_id": "a", "start": -1, "end": 5}]), "start must be >= 0"),
        (good(gold=[{"video_id": "a", "start": 5, "end": 5}]), "end must be greater than start"),
        (good(gold=[{"video_id": "a", "start": "x", "end": 5}]), "must be numbers"),
        (good(question="  "), "'question' must be a non-empty string"),
    ],
)
def test_errors_name_the_line(tmp_path, row, message):
    path = write(tmp_path, good(id="q00"), row)
    with pytest.raises(QuestionFileError, match=message):
        load_questions(path)


def test_optional_speaker_field(tmp_path):
    p = tmp_path / "q.jsonl"
    p.write_text(
        '{"id": "a", "question": "q", "answer": "x", "type": "attribution", "speaker": "Badshah",'
        ' "gold": [{"video_id": "v", "start": 1, "end": 2}]}\n'
        '{"id": "b", "question": "q", "answer": "x", "type": "fact",'
        ' "gold": [{"video_id": "v", "start": 1, "end": 2}]}\n'
    )
    a, b = load_questions(p)
    assert a.speaker == "Badshah"
    assert b.speaker == ""


def test_speaker_must_be_a_non_empty_string(tmp_path):
    p = tmp_path / "q.jsonl"
    p.write_text(
        '{"id": "a", "question": "q", "answer": "x", "type": "fact", "speaker": "",'
        ' "gold": [{"video_id": "v", "start": 1, "end": 2}]}\n'
    )
    with pytest.raises(QuestionFileError, match="speaker"):
        load_questions(p)
