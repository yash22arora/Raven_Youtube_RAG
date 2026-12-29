"""A human-annotated episode: who really speaks when, with real names.

File format (written by the annotation tool, one file per episode in bench/diarization/):

    {"schema_version": 1, "video_id": "CoolKWgGMiE", "title": "...", "url": "...",
     "duration": 2630.78, "updated_at": "...",
     "turns": [{"id": "...", "start": 6.247, "end": 29.522, "label": "Nikhil Kamath"}, ...]}

Only `video_id` and `turns` (start, end, label) are required; the rest is kept out of the way.
Turns that ask the next speaker something also carry `"question": true`, `"question_kind"`
(qa / follow_up / leading / challenge) and, when unsure, `"question_confidence": "low"`: the gold
labels for step 2f (asker accuracy). The annotation tool keeps keys it doesn't know.
`label` is the person's real name here, not a SPEAKER_xx label.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from raven.speakers.turns import Turn


class ReferenceFileError(ValueError):
    """The reference file is unreadable or does not follow the format."""


@dataclass(frozen=True, slots=True)
class Reference:
    video_id: str  # YouTube video id
    turns: list[Turn]  # label = the person's name
    title: str | None = None


def load_reference(path: str | Path) -> Reference:
    """Read and validate one reference file (video_id present, turns non-empty, start < end)."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReferenceFileError(f"{path}: cannot read reference ({exc})") from exc
    if not isinstance(data, dict):
        raise ReferenceFileError(f"{path}: expected a JSON object")
    video_id = data.get("video_id")
    if not isinstance(video_id, str) or not video_id.strip():
        raise ReferenceFileError(f"{path}: missing video_id")
    raw = data.get("turns")
    if not isinstance(raw, list) or not raw:
        raise ReferenceFileError(f"{path}: turns must be a non-empty list")
    turns: list[Turn] = []
    for i, item in enumerate(raw):
        try:
            turn = Turn.from_dict(item)
        except (KeyError, TypeError, ValueError) as exc:
            raise ReferenceFileError(f"{path}: turn #{i} needs start, end and label") from exc
        if not turn.label.strip():
            raise ReferenceFileError(f"{path}: turn #{i} has an empty label")
        if not turn.start < turn.end:
            raise ReferenceFileError(
                f"{path}: turn #{i} ({turn.label}) must have start < end, "
                f"got {turn.start} and {turn.end}"
            )
        turns.append(turn)
    title = data.get("title")
    return Reference(video_id.strip(), turns, title if isinstance(title, str) else None)
