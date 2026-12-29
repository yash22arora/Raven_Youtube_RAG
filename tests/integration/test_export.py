import json
from contextlib import contextmanager

import pytest
from typer.testing import CliRunner

from raven import cli
from raven.models import Transcript
from tests.factories import make_channel, make_video

pytestmark = pytest.mark.integration


def test_export_includes_video_metadata(db_session, tmp_path, monkeypatch):
    video = make_video(db_session, make_channel(db_session, name="Creator X"), title="My title")
    video.duration_seconds = 600
    video.description = "0:00 Intro\n1:00 NVIDIA"
    video.chapters = [{"start": 0.0, "end": 600.0, "title": "Intro"}]
    db_session.add(
        Transcript(video_id=video.id, language="en", is_generated=True, segments=[{"text": "hi"}])
    )
    db_session.flush()

    @contextmanager
    def fake_session():
        yield db_session

    monkeypatch.setattr(cli, "open_session", fake_session)
    result = CliRunner().invoke(cli.app, ["ingest", "export-transcripts", str(tmp_path)])

    assert result.exit_code == 0, result.output
    data = json.loads((tmp_path / f"{video.youtube_video_id}.json").read_text())
    assert data["video_id"] == video.youtube_video_id
    assert data["segments"] == [{"text": "hi"}]
    assert data["title"] == "My title"
    assert data["channel"] == "Creator X"
    assert data["duration_seconds"] == 600
    assert data["description"] == "0:00 Intro\n1:00 NVIDIA"
    assert data["published_at"].startswith("2026-12-07")
    assert data["chapters"] == [{"start": 0.0, "end": 600.0, "title": "Intro"}]
