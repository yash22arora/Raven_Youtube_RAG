"""Golden questions for the chunker benchmark.

One JSON object per line:

    {"id": "q01", "question": "...", "answer": "short reference answer",
     "type": "fact|number|opinion|explanation|comparison|attribution|qa",
     "gold": [{"video_id": "abc123", "start": 312.0, "end": 371.5}], "notes": "optional",
     "speaker": "optional: the person whose words answer it, scored with speaker purity"}

The answer is stored as TIME RANGES (not chunk ids) because every chunker cuts differently.
Blank lines and lines starting with `//` are ignored.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from raven.bench.metrics import GoldSpan

# attribution: "what did <person> say about X" (gold = that person's own words only)
# qa: "how did <person> answer when <asker> asked about X" (gold = the question and the answer)
QUESTION_TYPES = ("fact", "number", "opinion", "explanation", "comparison", "attribution", "qa")


class QuestionFileError(ValueError):
    """The questions file is malformed. The message names the offending line."""


@dataclass(frozen=True)
class BenchQuestion:
    id: str
    question: str
    answer: str
    type: str
    gold: list[GoldSpan]
    notes: str = ""
    speaker: str = ""


def _parse_gold(raw: object, where: str) -> list[GoldSpan]:
    if not isinstance(raw, list) or not raw:
        raise QuestionFileError(f"{where}: 'gold' must be a non-empty list")
    spans: list[GoldSpan] = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            raise QuestionFileError(f"{where}: gold[{i}] must be an object")
        for key in ("video_id", "start", "end"):
            if key not in item:
                raise QuestionFileError(f"{where}: gold[{i}] is missing '{key}'")
        video_id, start, end = item["video_id"], item["start"], item["end"]
        if not isinstance(video_id, str) or not video_id:
            raise QuestionFileError(f"{where}: gold[{i}].video_id must be a non-empty string")
        numbers = all(isinstance(x, int | float) and not isinstance(x, bool) for x in (start, end))
        if not numbers:
            raise QuestionFileError(f"{where}: gold[{i}] start/end must be numbers")
        if start < 0:
            raise QuestionFileError(f"{where}: gold[{i}] start must be >= 0 (got {start})")
        if end <= start:
            raise QuestionFileError(
                f"{where}: gold[{i}] end must be greater than start (got {start}..{end})"
            )
        spans.append(GoldSpan(video_id=video_id, start=float(start), end=float(end)))
    return spans


def load_questions(path: str | Path) -> list[BenchQuestion]:
    path = Path(path)
    questions: list[BenchQuestion] = []
    seen: set[str] = set()
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("//"):
            continue
        where = f"{path.name} line {lineno}"
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise QuestionFileError(f"{where}: invalid JSON ({exc.msg})") from exc
        if not isinstance(data, dict):
            raise QuestionFileError(f"{where}: expected a JSON object")
        for key in ("id", "question", "answer", "type", "gold"):
            if key not in data:
                raise QuestionFileError(f"{where}: missing required field '{key}'")
        for key in ("id", "question", "answer"):
            if not isinstance(data[key], str) or not data[key].strip():
                raise QuestionFileError(f"{where}: '{key}' must be a non-empty string")
        if data["id"] in seen:
            raise QuestionFileError(f"{where}: duplicate id {data['id']!r}")
        if data["type"] not in QUESTION_TYPES:
            raise QuestionFileError(
                f"{where}: unknown type {data['type']!r}; choose from {', '.join(QUESTION_TYPES)}"
            )
        speaker = data.get("speaker", "")
        if "speaker" in data and (not isinstance(speaker, str) or not speaker.strip()):
            raise QuestionFileError(f"{where}: 'speaker' must be a non-empty string if given")
        seen.add(data["id"])
        questions.append(
            BenchQuestion(
                id=data["id"],
                question=data["question"],
                answer=data["answer"],
                type=data["type"],
                gold=_parse_gold(data["gold"], where),
                notes=str(data.get("notes", "")),
                speaker=speaker,
            )
        )
    return questions
