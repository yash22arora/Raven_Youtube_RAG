"""Strong speaker-check guesses become `probable`; the admin confirms, rejects or reviews them;
a verified voice names the same person in other videos."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from raven.api.admin import get_brief_rebuilder, get_suggester
from raven.api.main import app
from raven.config import get_settings
from raven.db import get_session
from raven.models import Person, Transcript, TranscriptChunk, VideoSpeaker
from raven.speakers.pipeline import diarize_videos, suggest_voices, voices_to_check
from raven.speakers.turns import Turn
from tests.factories import make_channel, make_video
from tests.integration.test_speakers_pipeline import FakeDiarizer, give_audio

pytestmark = pytest.mark.integration
TOKEN = "admin-token-test"


def talk_video(
    session, tmp_path, yid, title="WTF Is Don't Die? | Nikhil Kamath with Bryan Johnson"
):
    video = make_video(session, make_channel(session), title=title)
    video.youtube_video_id, video.transcript_status = yid, "fetched"
    segs = [
        {"text": "So why did you leave Google?", "start": 0.0, "duration": 40.0},
        {"text": "Because it was time.", "start": 40.0, "duration": 20.0},
        {"text": "Thanks for that.", "start": 60.0, "duration": 4.0},
        {"text": "Anytime.", "start": 64.0, "duration": 6.0},
    ]
    session.add(Transcript(video_id=video.id, language="en", is_generated=True, segments=segs))
    session.flush()
    give_audio(tmp_path, yid)
    turns = [Turn(0.0, 40.0, "SPEAKER_00"), Turn(40.0, 60.0, "SPEAKER_01")]
    turns += [Turn(60.0, 64.0, "SPEAKER_00"), Turn(64.0, 70.0, "SPEAKER_01")]
    diarize_videos(session, FakeDiarizer(turns, {}), tmp_path)
    return video


def model_guessing(name="Bryan Johnson", confidence=0.9, label="SPEAKER_01"):
    def model(system, user):
        return {
            "people": ["Bryan Johnson", "Nikhil Kamath"],
            "voices": {
                label: {"name": name, "reason": "Talks about Don't Die.", "confidence": confidence}
            },
        }

    return model


def rows(db, video):
    db.expire_all()
    return {
        r.label: r
        for r in db.scalars(select(VideoSpeaker).where(VideoSpeaker.video_id == video.id))
    }


@pytest.fixture
def video(db_session, tmp_path):
    return talk_video(db_session, tmp_path, "t")


def test_a_strong_guess_is_applied_as_probable_and_the_chunks_carry_it(db_session, video):
    out = suggest_voices(db_session, video, model_guessing())
    assert out["SPEAKER_01"].strong
    r = rows(db_session, video)["SPEAKER_01"]
    assert (r.person.name, r.attribution, r.method, r.confidence) == (
        "Bryan Johnson",
        "probable",
        "llm",
        0.9,
    )
    assert r.suggested_name == "Bryan Johnson" and r.suggestion_confidence == 0.9  # the why stays
    assert [v.label for v in voices_to_check(db_session, video)] == ["SPEAKER_00"]
    tagged = db_session.scalars(
        select(TranscriptChunk.speakers).where(TranscriptChunk.video_id == video.id)
    ).all()
    assert any("Bryan Johnson" in (s or []) for s in tagged)
    assert (
        db_session.scalar(select(Person).where(Person.name == "Bryan Johnson")).voice_embedding
        is None
    )


@pytest.mark.parametrize(
    ("model", "why"),
    [
        (model_guessing(confidence=0.6), "not sure enough"),
        (
            model_guessing(name="Nikhil Kamath", label="SPEAKER_01", confidence=0.95),
            "fine: in title",
        ),
    ],
)
def test_only_sure_guesses_named_in_the_details_are_applied(db_session, video, model, why):
    suggest_voices(db_session, video, model)
    r = rows(db_session, video)["SPEAKER_01"]
    if why == "not sure enough":
        assert r.attribution == "unknown" and r.suggested_name == "Bryan Johnson"
    else:
        assert r.attribution == "probable"


def test_a_name_only_in_the_opening_lines_is_never_applied(db_session, tmp_path):
    video = talk_video(db_session, tmp_path, "o", title="A conversation")
    video.description = ""
    db_session.flush()

    def model(system, user):  # grounded in the transcript only ("...why did you leave Google")
        return {"voices": {"SPEAKER_01": {"name": "Google", "reason": "x", "confidence": 0.99}}}

    suggest_voices(db_session, video, model)
    assert rows(db_session, video)["SPEAKER_01"].attribution == "unknown"


def test_an_unlinked_name_is_a_suggestion_only(db_session, video):
    suggest_voices(
        db_session, video, model_guessing(confidence=0.0), unlinked={"SPEAKER_01": "Bryan Johnson"}
    )
    assert rows(db_session, video)["SPEAKER_01"].attribution == "unknown"


def test_a_voice_profile_match_is_applied(db_session, video):
    db_session.add(Person(name="Nikhil Kamath", voice_embedding=[1.0, 0.0, 0.0]))
    rows(db_session, video)["SPEAKER_00"].embedding = [0.98, 0.02, 0.0]
    db_session.flush()
    suggest_voices(db_session, video, model_guessing(confidence=0.0))
    r = rows(db_session, video)["SPEAKER_00"]
    assert (r.person.name, r.attribution, r.method) == ("Nikhil Kamath", "probable", "voice")


def test_the_threshold_can_switch_it_off(db_session, video, monkeypatch):
    monkeypatch.setattr(get_settings(), "auto_probable_confidence", 1.1)
    suggest_voices(db_session, video, model_guessing(confidence=1.0))
    assert rows(db_session, video)["SPEAKER_01"].attribution == "unknown"


# ---------------------------------------------------------------------- admin: confirm / reject


@pytest.fixture
def admin(db_session, video, monkeypatch):
    monkeypatch.setattr(get_settings(), "admin_token", TOKEN)
    rebuilt = []
    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_suggester] = lambda: (
        lambda s, v: suggest_voices(s, v, model_guessing())
    )
    app.dependency_overrides[get_brief_rebuilder] = lambda: rebuilt.append
    client = TestClient(app, headers={"X-Admin-Token": TOKEN})
    client.rebuilt = rebuilt
    try:
        yield client
    finally:
        app.dependency_overrides.clear()


def test_the_voices_view_lists_probable_names_to_confirm(admin, db_session):
    body = admin.get("/admin/videos/t/voices").json()
    assert admin.rebuilt == ["t"]  # a guess was applied on first open: the brief is rebuilt
    assert [v["label"] for v in body["voices"]] == ["SPEAKER_00"]
    (p,) = body["probable"]
    assert (p["label"], p["name"], p["method"], p["confidence"]) == (
        "SPEAKER_01",
        "Bryan Johnson",
        "llm",
        0.9,
    )
    assert p["reason"] == "Talks about Don't Die." and p["clip"]["end"] > p["clip"]["start"]
    detail = TestClient(app).get("/videos/t").json()
    assert (detail["unnamed_voices"], detail["unconfirmed_voices"]) == (1, 1)


def test_confirm_makes_it_verified(admin, db_session, video):
    admin.get("/admin/videos/t/voices")
    r = admin.post("/admin/videos/t/voices/SPEAKER_01/confirm")
    assert r.status_code == 200 and r.json()["probable"] == []
    row = rows(db_session, video)["SPEAKER_01"]
    assert (row.attribution, row.method, row.suggested_name) == ("verified", "manual", None)
    assert row.person.voice_embedding is not None or row.embedding is None  # profile rebuilt
    assert admin.post("/admin/videos/t/voices/SPEAKER_00/confirm").status_code == 409  # unknown


def test_reject_puts_it_back_as_a_choice(admin, db_session, video):
    admin.get("/admin/videos/t/voices")
    admin.rebuilt.clear()
    r = admin.post("/admin/videos/t/voices/SPEAKER_01/reject")
    assert r.status_code == 200 and r.json()["probable"] == []
    back = next(v for v in r.json()["voices"] if v["label"] == "SPEAKER_01")
    assert back["suggested_name"] == "Bryan Johnson"  # still offered, no longer applied
    row = rows(db_session, video)["SPEAKER_01"]
    assert (row.attribution, row.person, row.suggestion_confidence) == ("unknown", None, None)
    assert admin.rebuilt == ["t"]
    assert admin.post("/admin/videos/t/voices/bad/reject").status_code == 400


def test_review_lists_everything_waiting(admin, db_session, tmp_path):
    talk_video(db_session, tmp_path, "u", title="Another one")
    admin.get("/admin/videos/t/voices")
    body = admin.get("/admin/review").json()
    assert [(p["video_id"], p["label"], p["name"]) for p in body["probable"]] == [
        ("t", "SPEAKER_01", "Bryan Johnson")
    ]
    assert {u["video_id"]: u["voices"] for u in body["unnamed"]} == {"t": 1, "u": 2}
    assert TestClient(app).get("/admin/review").status_code == 401


def test_verifying_a_voice_names_the_same_voice_in_other_videos(admin, db_session, video, tmp_path):
    other = talk_video(db_session, tmp_path, "u", title="Another one")
    here, there = rows(db_session, video), rows(db_session, other)  # (rows() expires the session)
    here["SPEAKER_01"].embedding = [0.0, 1.0, 0.0]
    there["SPEAKER_00"].embedding = [0.01, 0.99, 0.0]  # the same voice
    there["SPEAKER_01"].embedding = [1.0, 0.0, 0.0]  # someone else
    db_session.flush()
    r = admin.post("/admin/videos/t/voices/SPEAKER_01", json={"name": "Bryan Johnson"})
    assert r.status_code == 200
    there = rows(db_session, other)
    assert (
        there["SPEAKER_00"].person.name,
        there["SPEAKER_00"].attribution,
        there["SPEAKER_00"].method,
    ) == (
        "Bryan Johnson",
        "probable",
        "voice",
    )
    assert there["SPEAKER_01"].attribution == "unknown"
    assert admin.rebuilt == ["t", "u"]
