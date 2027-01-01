"""Admin-only endpoints: the speaker check (name a voice the pipeline left unknown).

Every request needs the `X-Admin-Token` header equal to ADMIN_TOKEN; with no ADMIN_TOKEN set,
admin is off (503). Only the admin can name voices: a verified name feeds that person's voice
profile, so a wrong one would spread to every later episode with them.
"""

import hmac
import logging
import re
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from raven.config import get_settings
from raven.db import get_engine, get_session
from raven.models import Diarization, Video, VideoSpeaker

log = logging.getLogger(__name__)
LABEL = re.compile(r"SPEAKER_\d{1,3}")


def require_admin(x_admin_token: Annotated[str | None, Header()] = None) -> None:
    expected = get_settings().admin_token
    if not expected:
        raise HTTPException(503, "Admin is off: no ADMIN_TOKEN is set on the server.")
    if not x_admin_token or not hmac.compare_digest(x_admin_token.encode(), expected.encode()):
        raise HTTPException(401, "Wrong or missing admin token.")


router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])
SessionDep = Annotated[Session, Depends(get_session)]


# ---------------------------------------------------------------------- swappable work (tests)


def _suggest(session: Session, video: Video) -> None:
    """Work out the suggestions for a video processed before the speaker check existed."""
    from raven.llm import DBCachedJSON, OpenAIJSON
    from raven.speakers.pipeline import suggest_voices

    suggest_voices(session, video, DBCachedJSON(OpenAIJSON(), session))


def get_suggester() -> Callable[[Session, Video], None]:
    return _suggest


def _rebuild_brief(youtube_video_id: str) -> None:
    """After a voice is named the brief's names are stale: rebuild it (runs after the response)."""
    from raven.briefs.build import BriefBuilder, build_and_store, thread_safe_answerer
    from raven.llm import DBCachedJSON, OpenAIJSON

    sessions = sessionmaker(bind=get_engine(), expire_on_commit=False)
    try:
        with sessions() as session:
            video = session.scalar(select(Video).where(Video.youtube_video_id == youtube_video_id))
            if video is None:
                return
            model = DBCachedJSON(OpenAIJSON(get_settings().brief_model), session)
            builder = BriefBuilder(model, thread_safe_answerer(sessions))
            build_and_store(session, video, builder, redo=True)
            session.commit()
    except Exception:  # the name is saved either way; a stale brief can be rebuilt by hand
        log.exception("brief rebuild after naming %s failed", youtube_video_id)


def get_brief_rebuilder() -> Callable[[str], None]:
    return _rebuild_brief


# ---------------------------------------------------------------------- schemas


class Clip(BaseModel):
    start: float
    end: float


class VoiceToCheck(BaseModel):
    label: str
    seconds: float
    share: float  # of all the speech in the video
    clip: Clip | None  # a few seconds of only this voice (play it with the YouTube player)
    suggested_name: str | None
    reason: str | None


class ProbableVoice(BaseModel):
    """A name applied without a human: confirm it (verified) or reject it (unknown)."""

    label: str
    name: str
    method: str | None  # voice (a saved profile matched) | llm
    confidence: float | None
    reason: str | None  # why, when the speaker check's guess put it there
    seconds: float
    clip: Clip | None


class VoicesView(BaseModel):
    video_id: str
    title: str
    people: list[str]  # named in the title / description / chapters
    named: list[str]  # already on a voice of this video
    voices: list[VoiceToCheck]  # unknown: name them
    probable: list[ProbableVoice] = []  # named by the pipeline: confirm or reject


class ReviewItem(ProbableVoice):
    video_id: str
    title: str


class Review(BaseModel):
    """Everything waiting for the admin, across videos."""

    probable: list[ReviewItem]  # newest videos first
    unnamed: list[dict]  # [{video_id, title, voices}] videos with voices still unknown


class NameVoice(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    same_person: bool = False  # this name is already on another voice, and it's the same person


# ---------------------------------------------------------------------- endpoints


def _video(session: Session, video_id: str) -> Video:
    video = session.scalar(select(Video).where(Video.youtube_video_id == video_id))
    if video is None:
        raise HTTPException(404, f"no video {video_id}")
    return video


def _view(session: Session, video: Video) -> VoicesView:
    from raven.speakers.pipeline import (
        display_names,
        non_speech,
        video_turns,
        voice_clip,
        voices_to_check,
    )

    rows = voices_to_check(session, video)
    diarization = session.scalar(select(Diarization).where(Diarization.video_id == video.id))
    turns = video_turns(diarization, drop=non_speech(session, diarization)) if diarization else []
    total = sum(
        r.speaking_seconds
        for r in session.scalars(select(VideoSpeaker).where(VideoSpeaker.video_id == video.id))
    )
    voices = []
    for r in rows:
        clip = voice_clip(turns, r.label)
        voices.append(
            VoiceToCheck(
                label=r.label,
                seconds=round(r.speaking_seconds, 1),
                share=round(r.speaking_seconds / total, 3) if total else 0.0,
                clip=Clip(start=clip[0], end=clip[1]) if clip else None,
                suggested_name=r.suggested_name,
                reason=r.suggestion_reason,
            )
        )
    return VoicesView(
        video_id=video.youtube_video_id,
        title=video.title or "",
        people=list(video.people_mentioned or []),
        named=sorted(set(display_names(session, video.id).values())),
        voices=voices,
        probable=[_probable(r, turns) for r in _probable_rows(session, video.id)],
    )


def _probable_rows(session: Session, video_id: int) -> list[VideoSpeaker]:
    rows = session.scalars(
        select(VideoSpeaker).where(
            VideoSpeaker.video_id == video_id, VideoSpeaker.attribution == "probable"
        )
    ).all()
    return sorted(rows, key=lambda r: -r.speaking_seconds)


def _probable(row: VideoSpeaker, turns: list) -> ProbableVoice:
    from raven.speakers.pipeline import voice_clip

    clip = voice_clip(turns, row.label)
    name = row.person.name if row.person else ""
    return ProbableVoice(
        label=row.label,
        name=name,
        method=row.method,
        confidence=row.confidence,
        reason=row.suggestion_reason if row.suggested_name == name else None,
        seconds=round(row.speaking_seconds, 1),
        clip=Clip(start=clip[0], end=clip[1]) if clip else None,
    )


@router.get("/check")
def check() -> dict:
    """200 if the token is right (the UI's admin mode checks it once)."""
    return {"admin": True}


@router.get("/videos/{video_id}/voices")
def voices(
    video_id: str,
    session: SessionDep,
    background: BackgroundTasks,
    suggester: Annotated[Callable[[Session, Video], None], Depends(get_suggester)],
    rebuild: Annotated[Callable[[str], None], Depends(get_brief_rebuilder)],
) -> VoicesView:
    """The voices still unknown that speak enough to ask about, with a clip and a suggestion."""
    from raven.speakers.pipeline import voices_to_check

    video = _video(session, video_id)
    if video.people_mentioned is None and voices_to_check(session, video):
        before = len(voices_to_check(session, video))
        suggester(session, video)  # a video from before the speaker check: work them out once
        session.commit()
        if len(voices_to_check(session, video)) < before:  # a strong guess was applied
            background.add_task(rebuild, video_id)
    return _view(session, video)


@router.post("/videos/{video_id}/voices/{label}")
def name_voice(
    video_id: str,
    label: str,
    body: NameVoice,
    session: SessionDep,
    background: BackgroundTasks,
    rebuild: Annotated[Callable[[str], None], Depends(get_brief_rebuilder)],
) -> VoicesView:
    """Name a voice after listening: `verified`, feeds the person's voice profile, re-tags the
    chunks and exchanges; the brief is rebuilt in the background. 409 if the name is already on
    another voice (send same_person: true if it is one person split in two)."""
    from raven.speakers.pipeline import NamingError, set_speaker_names

    _label(label)
    video = _video(session, video_id)
    try:
        set_speaker_names(session, video_id, {label: body.name}, same_person=body.same_person)
    except NamingError as exc:
        status = 409 if "already on" in str(exc) else 400
        raise HTTPException(status, str(exc)) from exc
    row = session.scalar(
        select(VideoSpeaker).where(VideoSpeaker.video_id == video.id, VideoSpeaker.label == label)
    )
    if row is not None:
        row.suggested_name = row.suggestion_reason = row.suggestion_confidence = None
    session.commit()
    _after_verifying(session, video, [body.name.strip()], background, rebuild)
    return _view(session, video)


def _after_verifying(
    session: Session,
    video: Video,
    names: list[str],
    background: BackgroundTasks,
    rebuild: Callable[[str], None],
) -> None:
    """A verified voice changed someone's voice profile: name their voice in other videos too
    (probable), and rebuild the briefs whose names changed."""
    from raven.speakers.pipeline import spread_voice_profiles

    others = spread_voice_profiles(session, names, skip_video=video.id)
    session.commit()
    for vid in [video.youtube_video_id, *others]:
        background.add_task(rebuild, vid)


def _label(label: str) -> str:
    if not LABEL.fullmatch(label):
        raise HTTPException(400, "not a voice label")
    return label


@router.post("/videos/{video_id}/voices/{label}/confirm")
def confirm_voice(
    video_id: str,
    label: str,
    session: SessionDep,
    background: BackgroundTasks,
    rebuild: Annotated[Callable[[str], None], Depends(get_brief_rebuilder)],
) -> VoicesView:
    """The probable name on this voice is right: make it verified (voice profile, re-tag, and
    the same person's voice named in other videos). 409 if the voice has no probable name."""
    from raven.speakers.pipeline import set_speaker_names

    video = _video(session, video_id)
    row = session.scalar(
        select(VideoSpeaker).where(
            VideoSpeaker.video_id == video.id, VideoSpeaker.label == _label(label)
        )
    )
    if row is None or row.attribution != "probable" or row.person is None:
        raise HTTPException(409, "this voice has no probable name to confirm")
    name = row.person.name
    set_speaker_names(session, video_id, {label: name}, same_person=True)
    row = session.get(VideoSpeaker, row.id)
    row.suggested_name = row.suggestion_reason = row.suggestion_confidence = None
    session.commit()
    _after_verifying(session, video, [name], background, rebuild)
    return _view(session, video)


@router.post("/videos/{video_id}/voices/{label}/reject")
def reject_voice(
    video_id: str,
    label: str,
    session: SessionDep,
    background: BackgroundTasks,
    rebuild: Annotated[Callable[[str], None], Depends(get_brief_rebuilder)],
) -> VoicesView:
    """The name on this voice is wrong: back to unknown (the old guess stays as a choice, no
    longer applied). The brief is rebuilt without it."""
    from raven.speakers.pipeline import NamingError, unname_voice

    video = _video(session, video_id)
    try:
        unname_voice(session, video_id, _label(label))
    except NamingError as exc:
        raise HTTPException(400, str(exc)) from exc
    background.add_task(rebuild, video_id)
    return _view(session, video)


@router.get("/review")
def review(session: SessionDep) -> Review:
    """Everything waiting for the admin: every probable name (confirm / reject), newest videos
    first, and the videos that still have voices to name."""
    from raven.speakers.pipeline import non_speech, video_turns, voices_to_check

    probable: list[ReviewItem] = []
    unnamed: list[dict] = []
    videos = session.scalars(
        select(Video)
        .join(Diarization, Diarization.video_id == Video.id)
        .order_by(Video.published_at.desc())
    ).all()
    for video in videos:
        rows = _probable_rows(session, video.id)
        waiting = voices_to_check(session, video)
        if waiting:
            unnamed.append(
                {
                    "video_id": video.youtube_video_id,
                    "title": video.title or "",
                    "voices": len(waiting),
                }
            )
        if not rows:
            continue
        diarization = session.scalar(select(Diarization).where(Diarization.video_id == video.id))
        turns = video_turns(diarization, drop=non_speech(session, diarization))
        for r in rows:
            item = _probable(r, turns)
            probable.append(
                ReviewItem(
                    **item.model_dump(), video_id=video.youtube_video_id, title=video.title or ""
                )
            )
    return Review(probable=probable, unnamed=unnamed)
