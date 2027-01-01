"""Ingest jobs: a video added from the UI, run later by the home worker (MVP launch L5).

The hosted API calls `submit()`; the worker on the home machine calls `claim()`, then
`start_stage()` / `progress()` as it goes, then `finish()`, `reject()` or `fail()`. The UI reads
`job_view()`. Design and threat model: docs/PLAN.md, "L5 design".

Safety: a job is data, never code. The only field the worker acts on is `youtube_video_id`, and
it must match VIDEO_ID here (submit), in the database (a CHECK constraint) and again in the
worker (`assert_video_id`) before anything runs. No job field chooses a stage, a command, an
option or a path.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from raven.config import get_settings
from raven.models import IngestJob, TranscriptChunk, Video, WorkerStatus

VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")  # always used with fullmatch ($ would allow "\n")
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
SHORT_HOSTS = {"youtu.be", "www.youtu.be"}

# The pipeline, in order: (name, what the stepper says). The worker runs exactly these.
STAGES: list[tuple[str, str]] = [
    ("check", "Checking the video"),
    ("captions", "Captions and chapters"),
    ("audio", "Downloading the audio"),
    ("diarize", "Finding who speaks when"),
    ("name", "Naming the voices"),
    ("chunks", "Chunks and embeddings"),
    ("topics", "Chapter topics"),
    ("brief", "Episode summary"),
]
STAGE_NAMES = [name for name, _ in STAGES]
ACTIVE = ("queued", "running")
COUNTED = ("queued", "running", "done")  # rejected videos and our own failures don't count
MAX_ATTEMPTS = 2  # an interrupted job is queued again once


class BadLink(ValueError):
    """Not a YouTube video link we accept; the message is shown to the user."""


class UnsafeJob(RuntimeError):
    """A job row whose video id fails the check: the worker refuses to touch it."""


def parse_video_id(link: str) -> str:
    """The 11-character video id from a YouTube link (watch, youtu.be, embed, live) or a bare id.

    Shorts are refused (Raven is for long conversations). Anything else raises BadLink.
    """
    link = (link or "").strip()
    if VIDEO_ID.fullmatch(link):
        return link
    if "://" not in link:
        link = "https://" + link
    try:
        url = urlparse(link)
    except ValueError as exc:
        raise BadLink("That doesn't look like a YouTube link.") from exc
    host = (url.hostname or "").lower()
    parts = [p for p in url.path.split("/") if p]
    candidate = None
    if url.scheme not in ("http", "https"):
        raise BadLink("That doesn't look like a YouTube link.")
    if host in SHORT_HOSTS and parts:
        candidate = parts[0]
    elif host in YOUTUBE_HOSTS:
        if parts[:1] == ["watch"]:
            candidate = (parse_qs(url.query).get("v") or [None])[0]
        elif len(parts) >= 2 and parts[0] in ("embed", "live", "v"):
            candidate = parts[1]
        elif len(parts) >= 2 and parts[0] == "shorts":
            raise BadLink("Shorts aren't supported: Raven is for long conversations.")
    else:
        raise BadLink("Only YouTube links are supported.")
    if not candidate or not VIDEO_ID.fullmatch(candidate):
        raise BadLink("That doesn't look like a YouTube video link.")
    return candidate


def assert_video_id(video_id: str) -> str:
    """The worker's own check, before it does anything with a job."""
    if not isinstance(video_id, str) or not VIDEO_ID.fullmatch(video_id):
        raise UnsafeJob(f"refusing job with video id {video_id!r}")
    return video_id


def day_start(now: datetime | None = None) -> datetime:
    """Midnight today in `limits_timezone` (as an aware datetime): daily limits reset then."""
    tz = ZoneInfo(get_settings().limits_timezone)
    local = (now or datetime.now(UTC)).astimezone(tz)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def next_reset(now: datetime | None = None) -> datetime:
    return day_start(now) + timedelta(days=1)


# ---------------------------------------------------------------------- submitting


@dataclass
class Submission:
    """What `submit` decided. outcome: queued | existing_job | existing_video | limited."""

    outcome: str
    youtube_video_id: str
    job: IngestJob | None = None
    message: str = ""
    retry_at: datetime | None = None


def ingested(session: Session, youtube_video_id: str) -> Video | None:
    """The video if it is already searchable (it has chunks), else None."""
    video = session.scalar(select(Video).where(Video.youtube_video_id == youtube_video_id))
    if video is None:
        return None
    has_chunks = session.scalar(
        select(TranscriptChunk.id).where(TranscriptChunk.video_id == video.id).limit(1)
    )
    return video if has_chunks else None


def active_job(session: Session, youtube_video_id: str) -> IngestJob | None:
    return session.scalar(
        select(IngestJob).where(
            IngestJob.youtube_video_id == youtube_video_id, IngestJob.status.in_(ACTIVE)
        )
    )


def jobs_since(session: Session, since: datetime, client_hash: str | None = None) -> int:
    query = (
        select(func.count())
        .select_from(IngestJob)
        .where(IngestJob.created_at >= since, IngestJob.status.in_(COUNTED))
    )
    if client_hash is not None:
        query = query.where(IngestJob.client_hash == client_hash)
    return session.scalar(query) or 0


def submit(
    session: Session, link: str, client_hash: str | None, now: datetime | None = None
) -> Submission:
    """Queue a video, unless it is already in (-> its page), already queued (-> that job) or the
    caller or everyone together is over today's limit. Raises BadLink for anything that isn't a
    YouTube video link. Commits nothing: the caller does."""
    settings = get_settings()
    video_id = parse_video_id(link)
    if ingested(session, video_id) is not None:
        return Submission("existing_video", video_id, message="Already in Raven.")
    existing = active_job(session, video_id)
    if existing is not None:
        return Submission("existing_job", video_id, existing, "Already being added.")
    since = day_start(now)
    limits = settings.rate_limits_enabled
    if (
        limits
        and client_hash is not None
        and jobs_since(session, since, client_hash) >= settings.new_videos_per_ip_day
    ):
        return Submission(
            "limited",
            video_id,
            message=f"You can add {settings.new_videos_per_ip_day} new video a day.",
            retry_at=next_reset(now),
        )
    if limits and jobs_since(session, since) >= settings.new_videos_per_day:
        return Submission(
            "limited",
            video_id,
            message="Raven has added all the videos it can today.",
            retry_at=next_reset(now),
        )
    job = IngestJob(
        id=uuid.uuid4().hex[:12],
        youtube_video_id=video_id,
        client_hash=client_hash,
        status="queued",
        stages={},
    )
    try:
        with session.begin_nested():
            session.add(job)
    except IntegrityError:  # someone queued the same video a moment ago
        existing = active_job(session, video_id)
        return Submission("existing_job", video_id, existing, "Already being added.")
    return Submission("queued", video_id, job, "Queued.")


# ---------------------------------------------------------------------- the worker side


def _now() -> datetime:
    return datetime.now(UTC)


def touch_worker(session: Session, name: str, version: str | None, current_job: str | None):
    """Record that the worker polled; returns its row (with `paused`)."""
    row = session.get(WorkerStatus, name)
    if row is None:
        row = WorkerStatus(name=name, paused=False)
        session.add(row)
    row.last_seen_at = _now()
    row.version = version
    row.current_job = current_job
    session.flush()
    return row


def set_paused(session: Session, name: str, paused: bool) -> None:
    row = session.get(WorkerStatus, name) or WorkerStatus(name=name)
    row.paused = paused
    session.add(row)
    session.flush()


def reclaim_stale(session: Session, now: datetime | None = None) -> int:
    """A running job with no heartbeat for `worker_stale_minutes` was interrupted (the machine
    slept or the worker stopped): queue it again, or fail it after MAX_ATTEMPTS."""
    now = now or _now()
    cutoff = now - timedelta(minutes=get_settings().worker_stale_minutes)
    stale = list(
        session.scalars(
            select(IngestJob)
            .where(IngestJob.status == "running", IngestJob.heartbeat_at < cutoff)
            .with_for_update(skip_locked=True)
        )
    )
    for job in stale:
        _requeue_or_fail(job, now)
    session.flush()
    return len(stale)


def release_own(session: Session, worker: str, now: datetime | None = None) -> int:
    """At worker start-up: jobs this worker left running were interrupted (Ctrl-C, a crash).
    Queue them again (or fail them after MAX_ATTEMPTS) without waiting for the stale timeout."""
    now = now or _now()
    rows = list(
        session.scalars(
            select(IngestJob)
            .where(IngestJob.status == "running", IngestJob.worker == worker)
            .with_for_update(skip_locked=True)
        )
    )
    for job in rows:
        _requeue_or_fail(job, now)
    session.flush()
    return len(rows)


def _requeue_or_fail(job: IngestJob, now: datetime) -> None:
    if job.attempts >= MAX_ATTEMPTS:
        job.status, job.finished_at = "failed", now
        job.error = "interrupted: the home machine stopped while processing"
    else:
        job.status, job.stage, job.stage_progress = "queued", None, None
        job.message = "Interrupted; queued again."


def claim(session: Session, worker: str, now: datetime | None = None) -> IngestJob | None:
    """The oldest queued job, locked so two workers never take the same one. Its video id is
    checked before it is returned; a bad one is failed and skipped."""
    now = now or _now()
    while True:
        job = session.scalar(
            select(IngestJob)
            .where(IngestJob.status == "queued")
            .order_by(IngestJob.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if job is None:
            return None
        try:
            assert_video_id(job.youtube_video_id)
        except UnsafeJob as exc:
            job.status, job.error, job.finished_at = "failed", str(exc), now
            session.flush()
            continue
        job.status, job.worker = "running", worker
        job.started_at = job.started_at or now
        job.heartbeat_at = now
        job.attempts += 1
        job.message = None
        session.flush()
        return job


def start_stage(session: Session, job: IngestJob, stage: str, message: str | None = None) -> None:
    """Close the running stage (record its ms) and open `stage`."""
    if stage not in STAGE_NAMES:
        raise ValueError(f"unknown stage {stage!r}")
    now = _now()
    stages = dict(job.stages or {})
    if job.stage and job.stage in stages and "started" in stages[job.stage]:
        _close(stages, job.stage, now)
    stages[stage] = {"started": now.isoformat()}
    job.stages, job.stage, job.stage_progress = stages, stage, None
    job.message, job.heartbeat_at = message, now
    session.flush()


def progress(session: Session, job: IngestJob, fraction: float | None, message: str | None = None):
    """Heartbeat, plus how far through the current stage (0-1) when the stage can tell."""
    job.stage_progress = None if fraction is None else max(0.0, min(1.0, fraction))
    if message is not None:
        job.message = message
    job.heartbeat_at = _now()
    session.flush()


def _close(stages: dict, stage: str, now: datetime) -> None:
    started = datetime.fromisoformat(stages[stage]["started"])
    stages[stage] = {"ms": int((now - started).total_seconds() * 1000)}


def _end(session: Session, job: IngestJob, status: str, message: str | None, error: str | None):
    now = _now()
    stages = dict(job.stages or {})
    if job.stage and "started" in stages.get(job.stage, {}):
        _close(stages, job.stage, now)
    job.stages, job.status, job.finished_at, job.heartbeat_at = stages, status, now, now
    job.stage_progress = None
    job.message, job.error = message, error
    session.flush()


def finish(session: Session, job: IngestJob, video_id: int | None) -> None:
    job.video_id = video_id
    _end(session, job, "done", "Ready.", None)


def reject(session: Session, job: IngestJob, reason: str) -> None:
    """The video can't be added (too long, no English captions, live, private...). Doesn't count
    against the submitter's daily limit."""
    _end(session, job, "rejected", reason, None)


def fail(session: Session, job: IngestJob, error: str) -> None:
    """Our side broke. Doesn't count against the submitter's limit either."""
    _end(session, job, "failed", "Something went wrong on our side.", error[:2000])


def still_wanted(session: Session, job_id: str) -> bool:
    """False if the job was reclaimed or failed by someone else meanwhile (stop working on it)."""
    status = session.scalar(select(IngestJob.status).where(IngestJob.id == job_id))
    return status == "running"


# ---------------------------------------------------------------------- what the UI shows


def queue_position(session: Session, job: IngestJob) -> int | None:
    if job.status != "queued":
        return None
    ahead = session.scalar(
        select(func.count())
        .select_from(IngestJob)
        .where(IngestJob.status == "queued", IngestJob.created_at < job.created_at)
    )
    return (ahead or 0) + 1


def worker_seen(session: Session) -> datetime | None:
    return session.scalar(select(func.max(WorkerStatus.last_seen_at)))


def job_view(session: Session, job: IngestJob, now: datetime | None = None) -> dict:
    """Everything the stepper needs, as plain JSON."""
    now = now or _now()
    seen = worker_seen(session)
    online = seen is not None and now - seen <= timedelta(
        minutes=get_settings().worker_online_minutes
    )
    done_stages = job.stages or {}
    current = STAGE_NAMES.index(job.stage) if job.stage in STAGE_NAMES else -1
    steps = []
    for i, (name, label) in enumerate(STAGES):
        info = done_stages.get(name, {})
        if "ms" in info:
            state = "done"
        elif name == job.stage and job.status == "running":
            state = "running"
        elif name == job.stage and job.status in ("failed", "rejected"):
            state = job.status
        elif job.status == "done" or (current >= 0 and i < current):
            state = "skipped"  # a resumed job finds earlier work already there
        else:
            state = "pending"
        started = info.get("started") if state == "running" else None
        steps.append(
            {
                "name": name,
                "label": label,
                "state": state,
                "ms": info.get("ms"),
                "started_at": started,
            }
        )
    video = session.get(Video, job.video_id) if job.video_id else None
    return {
        "job_id": job.id,
        "youtube_video_id": job.youtube_video_id,
        "title": video.title if video else None,
        "status": job.status,
        "stage": job.stage,
        "stage_progress": job.stage_progress,
        "message": job.message,
        "steps": steps,
        "queue_position": queue_position(session, job),
        "worker_online": online,
        "worker_last_seen": seen.isoformat() if seen else None,
        "video_id": video.youtube_video_id if video else None,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


TERMINAL = ("done", "failed", "rejected")


def recent_jobs(session: Session, hours: float = 24, limit: int = 20) -> list[IngestJob]:
    """Jobs still queued or running, and ones that ended in the last `hours`, newest first."""
    cutoff = _now() - timedelta(hours=hours)
    return list(
        session.scalars(
            select(IngestJob)
            .where(IngestJob.status.in_(ACTIVE) | (IngestJob.created_at >= cutoff))
            .order_by(IngestJob.created_at.desc())
            .limit(limit)
        )
    )


def pending_count(session: Session) -> int:
    return (
        session.scalar(
            select(func.count()).select_from(IngestJob).where(IngestJob.status == "queued")
        )
        or 0
    )
