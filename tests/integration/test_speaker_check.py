"""The speaker check end to end: stored guesses, the admin endpoints, naming from the UI."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from raven.api.admin import get_brief_rebuilder, get_suggester
from raven.api.main import app
from raven.config import get_settings
from raven.db import get_session
from raven.models import Person, VideoSpeaker
from raven.speakers.pipeline import auto_name_videos, suggest_voices, voices_to_check
from tests.integration.test_speakers_pipeline import _talk_video, name_label

pytestmark = pytest.mark.integration
TOKEN = "wiwTMfJxFgjG-test"


def guess_model(system, user):
    if "best guess" in system:
        return {
            "people": ["Bryan Johnson", "Nikhil Kamath"],
            "voices": {"SPEAKER_01": {"name": "Bryan Johnson", "reason": "The clip is about him."}},
        }
    return {}  # the naming step: nobody can be named from the evidence


@pytest.fixture
def video(db_session, tmp_path):
    v = _talk_video(db_session, tmp_path)
    v.title = "WTF Is Don't Die? | Nikhil Kamath with Bryan Johnson"
    v.transcript_status = "fetched"  # what the episode page needs
    db_session.flush()
    return v


def rows(db):
    db.expire_all()
    return {r.label: r for r in db.scalars(select(VideoSpeaker))}


def test_naming_leaves_the_voices_unknown_but_stores_the_guess(db_session, video):
    auto_name_videos(db_session, model=guess_model)
    r = rows(db_session)
    assert r["SPEAKER_01"].attribution == "unknown" and r["SPEAKER_01"].person is None
    assert (r["SPEAKER_01"].suggested_name, r["SPEAKER_01"].suggestion_reason) == (
        "Bryan Johnson",
        "The clip is about him.",
    )
    assert r["SPEAKER_00"].suggested_name is None
    assert video.people_mentioned == ["Bryan Johnson", "Nikhil Kamath"]


def test_an_unlinked_name_from_naming_becomes_the_suggestion(db_session, video):
    suggest_voices(db_session, video, guess_model, unlinked={"SPEAKER_00": "Nikhil Kamath"})
    r = rows(db_session)
    assert r["SPEAKER_00"].suggested_name == "Nikhil Kamath"
    assert "nothing said in it ties" in r["SPEAKER_00"].suggestion_reason


def test_a_voice_that_matches_a_saved_profile_is_suggested_by_it_not_guessed(db_session, video):
    asked = []

    def model(system, user):
        asked.append(user)
        return guess_model(system, user)

    db_session.add(Person(name="Nikhil Kamath", voice_embedding=[1.0, 0.0, 0.0]))
    r = rows(db_session)
    r["SPEAKER_00"].embedding = [0.97, 0.05, 0.0]  # close to Nikhil's profile
    r["SPEAKER_01"].embedding = [0.0, 1.0, 0.0]  # nobody's
    db_session.flush()
    out = suggest_voices(db_session, video, model)
    r = rows(db_session)
    assert r["SPEAKER_00"].suggested_name == "Nikhil Kamath"
    assert "voice matches Nikhil Kamath's saved voice profile" in r["SPEAKER_00"].suggestion_reason
    assert out["SPEAKER_00"].name == "Nikhil Kamath" and out["SPEAKER_00"].method == "voice"
    # the matched voice never reaches the LLM, and its name is not guessed again for another
    assert "\nSPEAKER_00:" not in asked[0] and "\nSPEAKER_01:" in asked[0]
    assert "Already named in this video (not these): Nikhil Kamath" in asked[0]
    assert r["SPEAKER_01"].suggested_name == "Bryan Johnson"


def test_people_are_still_listed_when_every_voice_matches_a_profile(db_session, video):
    db_session.add(Person(name="Nikhil Kamath", voice_embedding=[1.0, 0.0, 0.0]))
    db_session.add(Person(name="Bryan Johnson", voice_embedding=[0.0, 1.0, 0.0]))
    r = rows(db_session)
    r["SPEAKER_00"].embedding, r["SPEAKER_01"].embedding = [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]
    db_session.flush()
    suggest_voices(db_session, video, guess_model)
    assert video.people_mentioned == ["Bryan Johnson", "Nikhil Kamath"]
    assert {k: v.suggested_name for k, v in rows(db_session).items()} == {
        "SPEAKER_00": "Nikhil Kamath",
        "SPEAKER_01": "Bryan Johnson",
    }


def test_only_unknown_voices_that_speak_enough_are_checked(db_session, video):
    assert [r.label for r in voices_to_check(db_session, video)] == ["SPEAKER_00", "SPEAKER_01"]
    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath")
    rows(db_session)["SPEAKER_01"].speaking_seconds = 10.0
    db_session.flush()
    assert voices_to_check(db_session, video) == []


# ---------------------------------------------------------------------- the admin API


@pytest.fixture
def admin(db_session, video, monkeypatch):
    monkeypatch.setattr(get_settings(), "admin_token", TOKEN)
    suggested, rebuilt = [], []

    def suggester(session, v):
        suggested.append(v.youtube_video_id)
        suggest_voices(session, v, guess_model)

    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_suggester] = lambda: suggester
    app.dependency_overrides[get_brief_rebuilder] = lambda: rebuilt.append
    client = TestClient(app, headers={"X-Admin-Token": TOKEN})
    client.suggested, client.rebuilt = suggested, rebuilt
    try:
        yield client
    finally:
        app.dependency_overrides.clear()


def test_admin_needs_the_token(db_session, monkeypatch):
    plain = TestClient(app)
    monkeypatch.setattr(get_settings(), "admin_token", "")
    assert plain.get("/admin/check").status_code == 503  # no token configured: admin is off
    monkeypatch.setattr(get_settings(), "admin_token", TOKEN)
    assert plain.get("/admin/check").status_code == 401
    assert plain.get("/admin/check", headers={"X-Admin-Token": "nope"}).status_code == 401
    ok = plain.get("/admin/check", headers={"X-Admin-Token": TOKEN})
    assert ok.status_code == 200 and ok.json() == {"admin": True}
    assert plain.post("/admin/videos/t/voices/SPEAKER_01", json={"name": "X"}).status_code == 401


def test_voices_come_with_a_clip_and_the_guess_worked_out_once(admin, db_session):
    body = admin.get("/admin/videos/t/voices").json()
    assert admin.suggested == ["t"]  # a video from before the check: guessed on first open
    assert body["people"] == ["Bryan Johnson", "Nikhil Kamath"] and body["named"] == []
    v01 = next(v for v in body["voices"] if v["label"] == "SPEAKER_01")
    assert v01["suggested_name"] == "Bryan Johnson" and v01["reason"]
    assert v01["clip"]["end"] > v01["clip"]["start"] and 0 < v01["share"] < 1
    admin.get("/admin/videos/t/voices")
    assert admin.suggested == ["t"]  # not again
    assert admin.get("/admin/videos/nope/voices").status_code == 404


def test_naming_a_voice_verifies_it_and_rebuilds_the_brief(admin, db_session):
    public = TestClient(app)
    assert public.get("/videos/t").json()["unnamed_voices"] == 2
    admin.get("/admin/videos/t/voices")
    r = admin.post("/admin/videos/t/voices/SPEAKER_01", json={"name": "Bryan Johnson"})
    assert r.status_code == 200
    assert [v["label"] for v in r.json()["voices"]] == ["SPEAKER_00"]
    assert r.json()["named"] == ["Bryan Johnson"]
    row = rows(db_session)["SPEAKER_01"]
    assert (row.person.name, row.attribution, row.method) == ("Bryan Johnson", "verified", "manual")
    assert row.suggested_name is None and row.suggestion_reason is None
    assert admin.rebuilt == ["t"]
    speakers = public.get("/videos/t").json()
    assert speakers["unnamed_voices"] == 1
    assert {"name": "Bryan Johnson", "role": None, "attribution": "verified"} in [
        {k: s[k] for k in ("name", "role", "attribution")} for s in speakers["speakers"]
    ]


def test_a_name_already_on_another_voice_is_a_409_unless_same_person(admin):
    admin.post("/admin/videos/t/voices/SPEAKER_01", json={"name": "Bryan Johnson"})
    clash = admin.post("/admin/videos/t/voices/SPEAKER_00", json={"name": "Bryan Johnson"})
    assert clash.status_code == 409 and "already on" in clash.json()["detail"]
    same = admin.post(
        "/admin/videos/t/voices/SPEAKER_00", json={"name": "Bryan Johnson", "same_person": True}
    )
    assert same.status_code == 200 and same.json()["voices"] == []


def test_bad_labels_and_names_are_refused(admin):
    assert admin.post("/admin/videos/t/voices/rm%20-rf", json={"name": "X"}).status_code == 400
    assert admin.post("/admin/videos/t/voices/SPEAKER_77", json={"name": "X"}).status_code == 400
    assert admin.post("/admin/videos/t/voices/SPEAKER_01", json={"name": ""}).status_code == 422
