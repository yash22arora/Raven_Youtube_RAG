"""Reference files: format in raven/speakers/reference.py."""

import json

import pytest

from raven.speakers.reference import Reference, ReferenceFileError, load_reference
from raven.speakers.turns import Turn


def write(tmp_path, data) -> str:
    path = tmp_path / "ref.json"
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return str(path)


def test_loads_turns_title_and_ignores_extra_fields(tmp_path):
    path = write(
        tmp_path,
        {
            "schema_version": 1,
            "video_id": "abc",
            "title": "An episode",
            "duration": 100,
            "turns": [
                {"id": "x", "start": 1.5, "end": 4, "label": "Nikhil Kamath"},
                {"id": "y", "start": 4, "end": 9, "label": "Guest"},
            ],
        },
    )

    ref = load_reference(path)

    assert ref == Reference(
        "abc", [Turn(1.5, 4.0, "Nikhil Kamath"), Turn(4.0, 9.0, "Guest")], "An episode"
    )


def test_title_is_optional(tmp_path):
    path = write(tmp_path, {"video_id": "abc", "turns": [{"start": 0, "end": 1, "label": "A"}]})
    assert load_reference(path).title is None


@pytest.mark.parametrize(
    "data, message",
    [
        ({"turns": [{"start": 0, "end": 1, "label": "A"}]}, "video_id"),
        ({"video_id": "", "turns": [{"start": 0, "end": 1, "label": "A"}]}, "video_id"),
        ({"video_id": "abc"}, "non-empty"),
        ({"video_id": "abc", "turns": []}, "non-empty"),
        ({"video_id": "abc", "turns": [{"start": 0, "label": "A"}]}, "turn #0"),
        ({"video_id": "abc", "turns": [{"start": 0, "end": 1, "label": " "}]}, "empty label"),
        ({"video_id": "abc", "turns": [{"start": 5, "end": 5, "label": "A"}]}, "start < end"),
        ({"video_id": "abc", "turns": [{"start": 6, "end": 5, "label": "A"}]}, "start < end"),
        (["not", "an", "object"], "JSON object"),
        ("{broken", "cannot read"),
    ],
)
def test_invalid_files_are_rejected(tmp_path, data, message):
    with pytest.raises(ReferenceFileError, match=message):
        load_reference(write(tmp_path, data))


def test_missing_file(tmp_path):
    with pytest.raises(ReferenceFileError, match="cannot read"):
        load_reference(tmp_path / "nope.json")
