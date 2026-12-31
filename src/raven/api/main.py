"""HTTP API (contract in docs/api.md): /ask, /ask/stream, /videos, /health."""

import asyncio
import json
import queue
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload
from sse_starlette.sse import EventSourceResponse

from raven import __version__
from raven.api.deps import Answerer, get_answerer
from raven.api.schemas import (
    AskRequest,
    AskResponse,
    BriefPoint,
    Chapter,
    EpisodeBrief,
    SuggestedQuestion,
    VideoDetail,
    VideoSpeaker,
    VideoSummary,
)
from raven.citations import format_timestamp, youtube_timestamp_url
from raven.db import get_session, ping
from raven.models import Diarization, Video
from raven.models import EpisodeBrief as EpisodeBriefRow
from raven.models import VideoSpeaker as VideoSpeakerRow
from raven.traces import client_ip, hash_client

app = FastAPI(title="Raven", version=__version__)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

SessionDep = Annotated[Session, Depends(get_session)]
AnswererDep = Annotated[Answerer, Depends(get_answerer)]


@app.get("/health")
def health(session: SessionDep) -> dict:
    return {"status": "ok", "db": ping(session), "version": __version__}


def _client_hash(request: Request) -> str | None:
    remote = request.client.host if request.client else None
    return hash_client(client_ip(remote, request.headers.get("x-forwarded-for")))


@app.post("/ask")
def ask(body: AskRequest, answerer: AnswererDep, request: Request) -> AskResponse:
    return answerer.ask(
        body.question, body.video_ids, body.speaker, client_hash=_client_hash(request)
    )


_DONE = object()


@app.get("/ask/stream")
async def ask_stream(
    answerer: AnswererDep,
    request: Request,
    question: str = Query(min_length=1),
    video_ids: Annotated[list[str] | None, Query()] = None,
    speaker: str | None = None,
) -> EventSourceResponse:
    """Status events as the agent moves, then the validated answer (never unvalidated text)."""
    loop = asyncio.get_running_loop()
    events: queue.Queue = queue.Queue()
    client = _client_hash(request)

    def work() -> None:
        try:
            result = answerer.ask(
                question, video_ids, speaker, events_put_stage, client_hash=client
            )
            events.put(("result", result))
        except Exception as exc:  # surfaced as an `error` event, the stream still ends cleanly
            events.put(("error", str(exc) or exc.__class__.__name__))
        events.put(_DONE)

    def events_put_stage(stage: str) -> None:
        if stage != "done":  # the stream sends `done` itself, after the answer is ready
            events.put(("status", stage))

    task = loop.run_in_executor(None, work)

    async def stream():
        while True:
            try:
                item = events.get_nowait()
            except queue.Empty:
                await asyncio.sleep(0.01)
                continue
            if item is _DONE:
                break
            kind, value = item
            if kind == "status":
                yield {"event": "status", "data": json.dumps({"stage": value})}
            elif kind == "error":
                yield {"event": "error", "data": json.dumps({"message": value})}
            else:
                response: AskResponse = value
                yield {"event": "status", "data": json.dumps({"stage": "done"})}
                yield {"event": "answer", "data": json.dumps({"delta": response.answer})}
                for citation in response.citations:
                    yield {"event": "citation", "data": citation.model_dump_json()}
                yield {"event": "done", "data": response.model_dump_json()}
        await task

    return EventSourceResponse(stream())


def _thumbnail(video_id: str) -> str:
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


def _speakers(rows: list[VideoSpeakerRow]) -> list[VideoSpeaker]:
    """One entry per named person (a person can own several labels); unknown voices are left out."""
    rank = {"verified": 2, "probable": 1}
    best: dict[str, VideoSpeaker] = {}
    for row in sorted(rows, key=lambda r: -r.speaking_seconds):
        if row.person is None or row.attribution not in rank:
            continue
        current = best.get(row.person.name)
        if current is None or rank[row.attribution] > rank[current.attribution]:
            best[row.person.name] = VideoSpeaker(
                name=row.person.name,
                role=(row.role if row.role not in (None, "none", "unknown") else None),
                attribution=row.attribution,  # type: ignore[arg-type]
            )
    return list(best.values())


def _brief(row: EpisodeBriefRow | None, video_id: str) -> EpisodeBrief | None:
    if row is None:
        return None
    return EpisodeBrief(
        headline=row.headline,
        points=[BriefPoint(**p) for p in row.points],
        questions=[
            SuggestedQuestion(
                question=q["question"],
                start=q["start"],
                end=q["end"],
                url=youtube_timestamp_url(video_id, q["start"]),
                timestamp_label=format_timestamp(q["start"]),
            )
            for q in row.questions
        ],
        created_at=row.created_at.isoformat(),
    )


def _summary(video: Video, rows: list[VideoSpeakerRow], diarized: bool) -> dict:
    return {
        "video_id": video.youtube_video_id,
        "title": video.title,
        "channel": video.channel.name,
        "published_at": video.published_at.isoformat(),
        "duration": video.duration_seconds,
        "thumbnail_url": _thumbnail(video.youtube_video_id),
        "diarized": diarized,
        "speakers": _speakers(rows),
    }


def _with_briefs(session: Session, ids: list[int]) -> set[int]:
    return set(
        session.scalars(select(EpisodeBriefRow.video_id).where(EpisodeBriefRow.video_id.in_(ids)))
    )


def _load(session: Session, video_id: str | None = None) -> list[tuple[Video, list, bool]]:
    query = select(Video).options(selectinload(Video.channel))
    query = query.where(Video.transcript_status == "fetched")
    if video_id is not None:
        query = query.where(Video.youtube_video_id == video_id)
    videos = session.scalars(query.order_by(Video.published_at.desc())).all()
    ids = [v.id for v in videos]
    speakers = session.scalars(
        select(VideoSpeakerRow)
        .options(selectinload(VideoSpeakerRow.person))
        .where(VideoSpeakerRow.video_id.in_(ids))
    ).all()
    diarized = set(
        session.scalars(select(Diarization.video_id).where(Diarization.video_id.in_(ids)))
    )
    by_video: dict[int, list] = {}
    for row in speakers:
        by_video.setdefault(row.video_id, []).append(row)
    return [(v, by_video.get(v.id, []), v.id in diarized) for v in videos]


@app.get("/videos")
def list_videos(session: SessionDep) -> list[VideoSummary]:
    loaded = _load(session)
    briefs = _with_briefs(session, [v.id for v, _, _ in loaded])
    return [VideoSummary(**_summary(v, rows, d), has_brief=v.id in briefs) for v, rows, d in loaded]


@app.get("/videos/{video_id}")
def get_video(video_id: str, session: SessionDep) -> VideoDetail:
    found = _load(session, video_id)
    if not found:
        raise HTTPException(status_code=404, detail="video not found")
    video, rows, diarized = found[0]
    chapters = [
        Chapter(start=float(c["start"]), title=str(c["title"])) for c in (video.chapters or [])
    ]
    brief = _brief(session.get(EpisodeBriefRow, video.id), video.youtube_video_id)
    return VideoDetail(
        **_summary(video, rows, diarized),
        has_brief=brief is not None,
        chapters=chapters,
        brief=brief,
    )
