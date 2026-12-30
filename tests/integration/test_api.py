import pytest
from fastapi.testclient import TestClient

from raven.api.main import app
from raven.db import get_session

pytestmark = pytest.mark.integration


def test_health_reports_db_reachable(db_session):
    app.dependency_overrides[get_session] = lambda: db_session
    try:
        response = TestClient(app).get("/health")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json()["db"] is True


def _client(db_session):
    from raven.api.deps import get_answerer
    from raven.api.fake import FakeAnswerer

    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_answerer] = lambda: FakeAnswerer()
    return TestClient(app)


def test_videos_list_and_detail(db_session):
    from tests.factories import make_channel, make_video

    channel = make_channel(db_session)
    video = make_video(db_session, channel)
    video.transcript_status = "fetched"
    vid = video.youtube_video_id
    video.chapters = [{"start": 0.0, "end": 60.0, "title": "Intro"}]
    db_session.flush()
    try:
        client = _client(db_session)
        listing = client.get("/videos").json()
        detail = client.get(f"/videos/{vid}").json()
        missing = client.get("/videos/nope")
    finally:
        app.dependency_overrides.clear()
    assert vid in [v["video_id"] for v in listing]
    assert detail["thumbnail_url"] == f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
    assert detail["chapters"] == [{"start": 0.0, "title": "Intro"}]
    assert detail["diarized"] is False and detail["speakers"] == []
    assert missing.status_code == 404
