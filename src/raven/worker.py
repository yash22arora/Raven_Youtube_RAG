"""The home worker (MVP launch L5): runs videos added from the UI on the machine that can reach
YouTube and run pyannote.

`raven worker` polls the database for queued jobs (outbound connections only: nothing listens
on this machine), claims one, runs the fixed list of stages in `raven.jobs.STAGES`, and records
progress on the job row, which the UI streams. Polling is every `worker_poll_fast_s` after recent
activity and `worker_poll_slow_s` when idle.

Safety (threat model in docs/PLAN.md, "L5 design"): the job's video id is checked again here
before anything runs; the stages come from a constant, never from the job; every stage calls an
existing pipeline function with the id; nothing runs a shell (tests/unit/test_no_shell.py).
"""

import logging
import threading
import time
import traceback
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import func, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from raven import jobs
from raven.config import get_settings
from raven.models import Channel, IngestJob, Transcript, TranscriptChunk, Video, WorkerStatus

log = logging.getLogger(__name__)

MIN_SECONDS = 180  # shorter than this is a clip or a Short, not a conversation
BLOCK_BACKOFF = timedelta(minutes=30)  # YouTube refused this machine: leave it alone a while
REPORT_EVERY_S = 2.0  # at most one progress write per this many seconds


class Reject(Exception):  # noqa: N818 - it is an outcome, not an error
    """The video can't be added (private, live, too long, no English captions...). The message is
    shown to the person who submitted it."""


class Blocked(Exception):  # noqa: N818
    """YouTube is refusing requests from this machine. The job fails (it doesn't count against
    the submitter) and the worker stops claiming jobs for BLOCK_BACKOFF. No workarounds."""


Report = Callable[[float | None, str | None], None]


class Stages(Protocol):
    def run(self, stage: str, session: Session, ctx: dict, report: Report) -> None:
        """Run one stage for ctx["youtube_video_id"]; set ctx["video_id"] (db id) at check."""
        ...


Sessions = Callable[[], AbstractContextManager[Session]]


@dataclass
class Worker:
    sessions: Sessions
    stages: Stages
    name: str = "home"
    version: str = ""
    heartbeat_s: float | None = 30.0  # None: no heartbeat thread (tests)
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    blocked_until: float = 0.0
    last_activity: float = field(default=-1e9)

    # ------------------------------------------------------------------ one poll

    def run_once(self) -> str:
        """Poll once: claim a job and run it to the end. Returns paused | blocked | idle | done |
        rejected | failed | dropped."""
        with self.sessions() as session:
            row = jobs.touch_worker(session, self.name, self.version, None)
            paused = row.paused
            jobs.reclaim_stale(session)
            session.commit()
            if paused:
                return "paused"
            if self.clock() < self.blocked_until:
                return "blocked"
            job = jobs.claim(session, self.name)
            session.commit()
            if job is None:
                return "idle"
            self.last_activity = self.clock()
            try:
                return self._run(session, job)
            finally:
                jobs.touch_worker(session, self.name, self.version, None)
                session.commit()
                self.last_activity = self.clock()

    def _run(self, session: Session, job: IngestJob) -> str:
        job_id = job.id
        ctx: dict[str, Any] = {"youtube_video_id": jobs.assert_video_id(job.youtube_video_id)}
        log.info("job %s: %s", job_id, ctx["youtube_video_id"])
        jobs.touch_worker(session, self.name, self.version, job_id)
        session.commit()
        try:
            for stage in jobs.STAGE_NAMES:  # a constant: the job never picks what runs
                if not jobs.still_wanted(session, job_id):
                    log.warning("job %s was taken back; stopping", job_id)
                    return "dropped"
                job = session.get(IngestJob, job_id)
                jobs.start_stage(session, job, stage)
                session.commit()
                with self._heartbeat(session, job_id):
                    self.stages.run(stage, session, ctx, self._reporter(session, job_id))
                job = session.get(IngestJob, job_id)
                if ctx.get("video_id") and job.video_id is None:
                    job.video_id = ctx["video_id"]
                session.commit()
            jobs.finish(session, session.get(IngestJob, job_id), ctx.get("video_id"))
            session.commit()
            return "done"
        except Reject as exc:
            session.rollback()
            jobs.reject(session, session.get(IngestJob, job_id), str(exc))
            session.commit()
            return "rejected"
        except Blocked as exc:
            session.rollback()
            self.blocked_until = self.clock() + BLOCK_BACKOFF.total_seconds()
            jobs.fail(
                session, session.get(IngestJob, job_id), f"YouTube blocked this machine: {exc}"
            )
            session.commit()
            return "failed"
        except Exception as exc:
            session.rollback()
            log.error("job %s failed:\n%s", job_id, traceback.format_exc())
            jobs.fail(session, session.get(IngestJob, job_id), f"{type(exc).__name__}: {exc}")
            session.commit()
            return "failed"

    def _reporter(self, session: Session, job_id: str) -> Report:
        last = [0.0]

        def report(fraction: float | None, message: str | None = None) -> None:
            now = self.clock()
            if now - last[0] < REPORT_EVERY_S and fraction not in (0.0, 1.0):
                return
            last[0] = now
            jobs.progress(session, session.get(IngestJob, job_id), fraction, message)
            session.commit()

        return report

    def _heartbeat(self, session: Session, job_id: str) -> AbstractContextManager[None]:
        if self.heartbeat_s is None:
            return _nothing()
        return Heartbeat(session.get_bind(), job_id, self.name, self.heartbeat_s)

    # ------------------------------------------------------------------ the loop

    def poll_interval(self) -> float:
        s = get_settings()
        recent = self.clock() - self.last_activity < 10 * 60
        return float(s.worker_poll_fast_s if recent else s.worker_poll_slow_s)

    def loop(self, once: bool = False, should_stop: Callable[[], bool] = lambda: False) -> None:
        with self.sessions() as session:
            if jobs.release_own(session, self.name):
                log.info("queued again the job(s) this worker left unfinished")
            session.commit()
        while not should_stop():
            outcome = self.run_once()
            if outcome not in ("idle", "paused", "blocked"):
                log.info("job finished: %s", outcome)
                continue  # look for the next job straight away
            if once:
                return
            self.sleep(self.poll_interval())


class _nothing(AbstractContextManager):  # noqa: N801
    def __exit__(self, *exc: object) -> None:
        return None


class Heartbeat(AbstractContextManager):
    """While a long stage runs (diarizing an hour of audio takes a while), touch the job and the
    worker every `interval` seconds on a separate connection, so the job isn't taken for
    interrupted and the UI shows the machine as online."""

    def __init__(self, engine: Any, job_id: str, worker: str, interval: float) -> None:
        self.engine: Engine = getattr(engine, "engine", engine)
        self.job_id, self.worker, self.interval = job_id, worker, interval
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._beat, daemon=True)

    def __enter__(self) -> "Heartbeat":
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def _beat(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                with self.engine.begin() as conn:
                    conn.execute(
                        update(IngestJob)
                        .where(IngestJob.id == self.job_id, IngestJob.status == "running")
                        .values(heartbeat_at=func.now())
                    )
                    conn.execute(
                        update(WorkerStatus)
                        .where(WorkerStatus.name == self.worker)
                        .values(last_seen_at=func.now())
                    )
            except Exception:  # a missed beat is not worth killing the stage for
                log.warning("heartbeat failed", exc_info=True)


# ---------------------------------------------------------------------- the real stages


class PipelineStages:
    """Each stage calls the same pipeline functions as the `raven ingest / speakers / brief`
    commands, limited to the one video. Every step skips work already done, so a job that was
    interrupted simply runs again."""

    def __init__(self, youtube: Any, audio_dir: Path | None = None) -> None:
        self.youtube = youtube
        self.audio_dir = audio_dir or Path(get_settings().audio_dir)
        self._steps: dict[str, Callable[[Session, dict, Report], None]] = {
            "check": self.check,
            "captions": self.captions,
            "audio": self.audio,
            "diarize": self.diarize,
            "name": self.name,
            "chunks": self.chunks,
            "topics": self.topics,
            "brief": self.brief,
        }
        assert list(self._steps) == jobs.STAGE_NAMES

    def run(self, stage: str, session: Session, ctx: dict, report: Report) -> None:
        self._steps[stage](session, ctx, report)

    @staticmethod
    def _video(session: Session, ctx: dict) -> Video:
        video = session.get(Video, ctx["video_id"])
        assert video is not None and video.youtube_video_id == ctx["youtube_video_id"]
        return video

    def check(self, session: Session, ctx: dict, report: Report) -> None:
        settings = get_settings()
        vid = jobs.assert_video_id(ctx["youtube_video_id"])
        d = self.youtube.video_details(vid)
        if d is None or d.privacy == "private":
            raise Reject("This video is private, deleted or doesn't exist.")
        if d.live != "none":
            raise Reject("Live streams and premieres can be added once they have ended.")
        if d.duration_seconds > settings.max_video_minutes * 60:
            raise Reject(
                f"This video is {_duration(d.duration_seconds // 60)} long; Raven takes videos up "
                f"to {_duration(settings.max_video_minutes)}."
            )
        if d.duration_seconds < MIN_SECONDS:
            raise Reject("This video is too short: Raven is for long conversations.")
        if d.audio_language and not d.audio_language.lower().startswith("en"):
            raise Reject("Raven handles English videos for now.")
        channel = session.scalar(
            select(Channel).where(Channel.youtube_channel_id == d.youtube_channel_id)
        )
        if channel is None:
            info = self.youtube.resolve_channel(d.youtube_channel_id)
            # enabled=False: adding one video doesn't make `ingest discover` follow the channel
            channel = Channel(
                youtube_channel_id=info.youtube_channel_id,
                name=info.name,
                uploads_playlist_id=info.uploads_playlist_id,
                enabled=False,
            )
            session.add(channel)
            session.flush()
        video = session.scalar(select(Video).where(Video.youtube_video_id == vid))
        if video is None:
            video = Video(
                youtube_video_id=vid,
                channel_id=channel.id,
                title=d.title,
                description=d.description,
                published_at=d.published_at,
                duration_seconds=d.duration_seconds,
                transcript_status="pending",
            )
            session.add(video)
        elif video.transcript_status in ("failed", "unavailable"):
            video.transcript_status = "pending"  # try again: captions may have appeared
        session.flush()
        ctx["video_id"] = video.id

    def captions(self, session: Session, ctx: dict, report: Report) -> None:
        from raven.ingest.pipeline import fetch_transcripts
        from raven.youtube.chapters import YtDlpChapterSource
        from raven.youtube.transcripts import YouTubeTranscriptApiSource

        video = self._video(session, ctx)
        if video.transcript_status != "fetched":
            r = fetch_transcripts(
                session,
                YouTubeTranscriptApiSource(),
                video_ids=[video.id],
                chapter_source=YtDlpChapterSource(),
            )
            if r.blocked:
                raise Blocked("captions")
            session.refresh(video)
        if video.transcript_status == "unavailable":
            raise Reject("This video has no captions Raven can use.")
        if video.transcript_status != "fetched":
            raise RuntimeError(f"captions: status {video.transcript_status}")
        languages = session.scalars(
            select(Transcript.language).where(Transcript.video_id == video.id)
        ).all()
        if languages and not any(lang.lower().startswith("en") for lang in languages):
            raise Reject("Raven handles English videos for now.")

    def audio(self, session: Session, ctx: dict, report: Report) -> None:
        from raven.models import Diarization
        from raven.speakers.pipeline import fetch_audio
        from raven.youtube.audio import YtDlpAudioSource

        video = self._video(session, ctx)
        if session.scalar(select(Diarization.id).where(Diarization.video_id == video.id)):
            return  # diarized already: the audio isn't needed again
        r = fetch_audio(
            session, YtDlpAudioSource(), self.audio_dir, video_ids=[video.id], delay_seconds=0
        )
        if r.blocked:
            raise Blocked("audio")
        if r.failed:
            raise RuntimeError("audio download failed")

    def diarize(self, session: Session, ctx: dict, report: Report) -> None:
        from raven.speakers.diarize import PyannoteDiarizer
        from raven.speakers.pipeline import diarize_videos

        video = self._video(session, ctx)
        message = (
            "The slow part: pyannote is speed-listening to the whole episode, "
            "far faster than any human could."
        )
        report(0.0, message)
        r = diarize_videos(
            session,
            PyannoteDiarizer(
                token=get_settings().hf_token or None,
                progress=lambda fraction: report(fraction, message),
            ),
            self.audio_dir,
            video_ids=[video.id],
            delete_audio=True,
        )
        if r.missing_audio:
            raise RuntimeError("no audio to diarize")

    def name(self, session: Session, ctx: dict, report: Report) -> None:
        from raven.llm import DBCachedJSON, OpenAIJSON
        from raven.speakers.pipeline import auto_name_videos

        video = self._video(session, ctx)
        model = DBCachedJSON(OpenAIJSON(), session)
        auto_name_videos(session, video_ids=[video.id], model=model, apply=True)
        session.commit()

    def chunks(self, session: Session, ctx: dict, report: Report) -> None:
        from raven.bench.runner import embed_missing_chunks
        from raven.embeddings import CachedEmbedder, OpenAIEmbedder, PostgresEmbeddingStore
        from raven.ingest.chunking.preferred import DIARIZED_CHUNKER
        from raven.llm import DBCachedJSON, OpenAIJSON
        from raven.speakers.pipeline import (
            assign_chunk_speakers,
            assign_video_roles,
            build_exchanges,
            refresh_turns_chunks,
        )

        video = self._video(session, ctx)
        labeler = get_settings().question_labeler
        model = DBCachedJSON(OpenAIJSON(), session) if labeler == "llm" else None
        # the same order as `raven speakers exchanges`: names are in, so rebuild who asked whom
        build_exchanges(session, video_ids=[video.id], labeler=labeler, model=model)
        refresh_turns_chunks(session, video.id)
        session.commit()
        assign_chunk_speakers(session, video_ids=[video.id])
        assign_video_roles(session, video_ids=[video.id])
        made = session.scalar(
            select(func.count())
            .select_from(TranscriptChunk)
            .where(
                TranscriptChunk.video_id == video.id, TranscriptChunk.chunker == DIARIZED_CHUNKER
            )
        )
        if not made:
            raise RuntimeError("no chunks were made")
        report(0.5, "Embedding the chunks.")
        embed = CachedEmbedder(OpenAIEmbedder(), PostgresEmbeddingStore(session))
        embed_missing_chunks(session, DIARIZED_CHUNKER, embed, video_ids=[video.id])

    def topics(self, session: Session, ctx: dict, report: Report) -> None:
        from raven.ingest.pipeline import assign_chapters

        assign_chapters(session, video_ids=[self._video(session, ctx).id])
        session.commit()

    def brief(self, session: Session, ctx: dict, report: Report) -> None:
        from sqlalchemy.orm import sessionmaker

        from raven.briefs.build import BriefBuilder, build_and_store, thread_safe_answerer
        from raven.llm import DBCachedJSON, OpenAIJSON

        video = self._video(session, ctx)
        # the suggested questions are pre-answered in parallel, each with its own session
        sessions = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
        model = DBCachedJSON(OpenAIJSON(get_settings().brief_model), session)
        build_and_store(session, video, BriefBuilder(model, thread_safe_answerer(sessions)))
        session.commit()


def _duration(minutes: int) -> str:
    """270 -> "4.5 hours", 95 -> "1 h 35 min", 45 -> "45 minutes"."""
    if minutes < 60:
        return f"{minutes} minutes"
    if minutes % 30 == 0:
        hours = minutes / 60
        return f"{hours:g} hour" + ("" if hours == 1 else "s")
    return f"{minutes // 60} h {minutes % 60} min"


def preflight() -> list[str]:
    """What's missing before the worker can run a job (keys, pyannote)."""
    s = get_settings()
    problems = []
    if not s.youtube_api_key:
        problems.append("YOUTUBE_API_KEY is not set (the check stage reads video metadata)")
    if not s.openai_api_key:
        problems.append("OPENAI_API_KEY is not set (naming, embeddings, briefs)")
    if not s.hf_token:
        problems.append("HF_TOKEN is not set (pyannote models)")
    try:
        import pyannote.audio  # noqa: F401
    except ImportError:
        problems.append(
            "pyannote.audio is not in this environment. `uv run` removes extras a command didn't "
            "ask for (a plain `uv run pytest` drops it), so start the worker with:\n"
            "  uv run --extra diarize raven worker"
        )
    return problems
