"""HTTP API (contract in docs/api.md): /ask, /ask/stream, /videos, /health."""

import asyncio
import json
import queue
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload, sessionmaker
from sse_starlette.sse import EventSourceResponse

from raven import __version__, jobs
from raven.api.admin import router as admin_router
from raven.api.deps import Answerer, get_answerer
from raven.api.schemas import (
    AskRequest,
    AskResponse,
    BriefPoint,
    Chapter,
    EpisodeBrief,
    IngestJob,
    IngestRequest,
    IngestResponse,
    SuggestedQuestion,
    VideoDetail,
    VideoSpeaker,
    VideoSummary,
)
from raven.citations import format_timestamp, youtube_timestamp_url
from raven.db import get_engine, get_session, ping
from raven.limits import Limiter, Verdict
from raven.models import Diarization, Video
from raven.models import EpisodeBrief as EpisodeBriefRow
from raven.models import IngestJob as IngestJobRow
from raven.models import VideoSpeaker as VideoSpeakerRow
from raven.traces import client_ip, hash_client

app = FastAPI(title="Raven", version=__version__)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(admin_router)  # the speaker check (needs X-Admin-Token)

SessionDep = Annotated[Session, Depends(get_session)]


def get_job_sessions() -> Callable[[], AbstractContextManager[Session]]:
    """Short sessions for the progress stream: a request-scoped session may be closed before a
    streaming response ends, and each check must read the job fresh."""

    @contextmanager
    def sessions() -> Iterator[Session]:
        with sessionmaker(bind=get_engine(), expire_on_commit=False)() as session:
            yield session

    return sessions


JobSessionsDep = Annotated[Callable[[], AbstractContextManager[Session]], Depends(get_job_sessions)]


def get_limiter(sessions: JobSessionsDep) -> Limiter:
    """The rate limits (L3); tests replace it."""
    return Limiter(sessions)


LimiterDep = Annotated[Limiter, Depends(get_limiter)]


def _refused(verdict: Verdict) -> JSONResponse:
    """429 (this IP's limit) or 503 (the daily budget): {detail, retry_at} + Retry-After."""
    headers = {}
    if verdict.retry_at is not None:
        headers["Retry-After"] = str(max(1, int(verdict.retry_at.timestamp() - time.time())))
    body = {
        "detail": verdict.message,
        "retry_at": verdict.retry_at.isoformat() if verdict.retry_at else None,
    }
    return JSONResponse(body, status_code=verdict.status, headers=headers)


JOB_POLL_S = 2.0  # how often the progress stream re-reads the job
JOB_STREAM_MAX_S = 15 * 60  # then the stream ends; EventSource reconnects by itself
AnswererDep = Annotated[Answerer, Depends(get_answerer)]


@app.get("/health")
def health(session: SessionDep) -> dict:
    return {"status": "ok", "db": ping(session), "version": __version__}


def _client_hash(request: Request) -> str | None:
    remote = request.client.host if request.client else None
    return hash_client(client_ip(remote, request.headers.get("x-forwarded-for")))


@app.post("/ask", responses={429: {}, 503: {}})
def ask(body: AskRequest, answerer: AnswererDep, limiter: LimiterDep, request: Request):
    client = _client_hash(request)
    verdict = limiter.question(client)
    if not verdict.allowed:
        return _refused(verdict)
    return answerer.ask(body.question, body.video_ids, body.speaker, client_hash=client)


_DONE = object()


@app.get("/ask/stream", response_model=None, responses={429: {}, 503: {}})
async def ask_stream(
    answerer: AnswererDep,
    limiter: LimiterDep,
    request: Request,
    question: str = Query(min_length=1),
    video_ids: Annotated[list[str] | None, Query()] = None,
    speaker: str | None = None,
) -> EventSourceResponse | JSONResponse:  # the stream, or a 429 / 503
    """Status events as the agent moves, then the validated answer (never unvalidated text).
    Over a limit: a 429 / 503 JSON response instead of a stream."""
    client = _client_hash(request)
    verdict = await asyncio.to_thread(limiter.question, client)
    if not verdict.allowed:  # a plain 429 / 503 response, before any stream starts
        return _refused(verdict)
    loop = asyncio.get_running_loop()
    events: queue.Queue = queue.Queue()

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
    from raven.speakers.pipeline import voices_to_check

    return VideoDetail(
        **_summary(video, rows, diarized),
        has_brief=brief is not None,
        chapters=chapters,
        brief=brief,
        unnamed_voices=len(voices_to_check(session, video)) if diarized else 0,
        unconfirmed_voices=sum(1 for r in rows if r.attribution == "probable"),
    )


# ---------------------------------------------------------------------- add a video (L5)


def _job(session: Session, row: IngestJobRow) -> IngestJob:
    return IngestJob.model_validate(jobs.job_view(session, row))


@app.post("/ingest", status_code=202, responses={200: {}, 400: {}, 429: {}})
def ingest(body: IngestRequest, session: SessionDep, limiter: LimiterDep, request: Request):
    """Add a video: queue it for the home worker. 202 queued; 200 if it is already in Raven or
    already queued; 400 for anything that isn't a YouTube video link; 429 over today's limit;
    503 when the day's budget is spent."""
    try:
        r = jobs.submit(session, body.url, _client_hash(request))
    except jobs.BadLink as exc:
        raise HTTPException(400, str(exc)) from exc
    if r.outcome == "queued":
        verdict = limiter.new_video()
        if not verdict.allowed:
            session.rollback()
            return _refused(verdict)
    session.commit()
    out = IngestResponse(
        outcome=r.outcome,
        youtube_video_id=r.youtube_video_id,
        message=r.message,
        job=_job(session, r.job) if r.job else None,
        retry_at=r.retry_at.isoformat() if r.retry_at else None,
    )
    status = {"queued": 202, "limited": 429}.get(r.outcome, 200)
    headers = {}
    if r.retry_at is not None:
        headers["Retry-After"] = str(max(1, int(r.retry_at.timestamp() - time.time())))
    return JSONResponse(out.model_dump(), status_code=status, headers=headers)


@app.get("/ingest")
def list_ingest(session: SessionDep) -> list[IngestJob]:
    """Videos being added now, and ones that finished in the last 24 h (the library shows them)."""
    return [_job(session, row) for row in jobs.recent_jobs(session)]


@app.get("/ingest/{job_id}")
def get_ingest(job_id: str, session: SessionDep) -> IngestJob:
    row = session.get(IngestJobRow, job_id)
    if row is None:
        raise HTTPException(404, f"no job {job_id}")
    return _job(session, row)


@app.get("/ingest/{job_id}/events")
async def ingest_events(job_id: str, sessions: JobSessionsDep) -> EventSourceResponse:
    """`job` events with the stepper view whenever it changes, then `done` once the job has
    ended (done, failed or rejected). Reads the job every JOB_POLL_S; the worker writes it."""

    def snapshot() -> dict | None:
        with sessions() as session:
            session.expire_all()
            row = session.get(IngestJobRow, job_id)
            return None if row is None else _job(session, row).model_dump()

    if await asyncio.to_thread(snapshot) is None:
        raise HTTPException(404, f"no job {job_id}")

    async def stream():
        last, started = None, time.monotonic()
        while True:
            view = await asyncio.to_thread(snapshot)
            if view is None:
                return
            if view != last:
                yield {"event": "job", "data": json.dumps(view)}
                last = view
            if view["status"] in jobs.TERMINAL:
                yield {"event": "done", "data": json.dumps(view)}
                return
            if time.monotonic() - started > JOB_STREAM_MAX_S:
                return
            await asyncio.sleep(JOB_POLL_S)

    return EventSourceResponse(stream())


@app.get("/limits")
def limits(limiter: LimiterDep, request: Request) -> dict:
    """What this visitor has left today: {enabled, questions_per_day, questions_left,
    new_videos_per_day, new_videos_left, resting, resets_at}."""
    return limiter.usage(_client_hash(request))
