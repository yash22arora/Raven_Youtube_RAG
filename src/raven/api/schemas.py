"""API contract (docs/api.md). Extend only by adding optional fields; log it in the changelog."""

from typing import Literal

from pydantic import BaseModel, Field

Attribution = Literal["verified", "probable", "unknown"]
Stage = Literal["planning", "searching", "reading", "drafting", "validating", "done"]


class AskRequest(BaseModel):
    question: str = Field(min_length=1)
    video_ids: list[str] | None = None
    speaker: str | None = None


class Speaker(BaseModel):
    name: str
    attribution: Attribution
    role: str | None = None


class Citation(BaseModel):
    id: int
    video_id: str
    video_title: str
    channel: str
    start: float
    end: float
    url: str
    timestamp_label: str  # "08:42"
    speaker: Speaker | None = None
    quote: str | None = None  # exact words, only when the claim quotes
    excerpt: str  # the cited caption text, speaker-tagged lines


class Claim(BaseModel):
    id: int
    text: str
    citation_ids: list[int]


class ValidationIssue(BaseModel):
    claim_id: int
    code: str
    detail: str


class Validation(BaseModel):
    status: Literal["passed", "repaired", "skipped", "failed"]
    issues: list[ValidationIssue] = []


class Usage(BaseModel):
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: int


class AskResponse(BaseModel):
    answer_id: str
    question: str
    status: Literal["answered", "abstained"]
    answer: str  # markdown, citation markers like [1] [2]
    claims: list[Claim]
    citations: list[Citation]
    validation: Validation
    usage: Usage


class StatusEvent(BaseModel):
    stage: Stage


class AnswerEvent(BaseModel):
    delta: str


class ErrorEvent(BaseModel):
    message: str


class VideoSpeaker(BaseModel):
    name: str
    role: str | None = None
    attribution: Attribution


class VideoSummary(BaseModel):
    video_id: str
    title: str
    channel: str
    published_at: str  # ISO 8601
    duration: int | None = None  # seconds
    thumbnail_url: str
    diarized: bool
    speakers: list[VideoSpeaker]
    has_brief: bool = False  # added 31 Dec 2026: a summary + suggested questions exist


class Chapter(BaseModel):
    start: float
    title: str


class BriefPoint(BaseModel):
    text: str
    citations: list[Citation]  # each checked by the citation validator when the brief was built


class SuggestedQuestion(BaseModel):
    question: str
    start: float  # where the answer is in the video
    end: float
    url: str
    timestamp_label: str


class EpisodeBrief(BaseModel):
    """A cited summary and suggested questions, built once per video at ingestion."""

    headline: str | None = None
    points: list[BriefPoint]
    questions: list[SuggestedQuestion]  # each one was answered by the agent while building
    created_at: str  # ISO 8601


class VideoDetail(VideoSummary):
    chapters: list[Chapter]
    brief: EpisodeBrief | None = None  # added 31 Dec 2026 (changelog); None = not built yet
    # voices still unknown that speak enough to ask about (the admin's "Who is this?"; 1 Jan 2027)
    unnamed_voices: int = 0
    # voices named by the pipeline without a human ("probably X"): the admin's "Confirm names"
    unconfirmed_voices: int = 0


# ---------------------------------------------------------------------- add a video (L5)


class IngestRequest(BaseModel):
    url: str = Field(min_length=1, max_length=500, description="YouTube link or 11-char video id")


class JobStep(BaseModel):
    name: str
    label: str
    state: Literal["pending", "running", "done", "skipped", "failed", "rejected"]
    ms: int | None = None
    started_at: str | None = None  # only on the running step: show the time elapsed


class IngestJob(BaseModel):
    """One video being added, as the stepper shows it."""

    job_id: str
    youtube_video_id: str
    title: str | None = None  # known once the check stage has run
    status: Literal["queued", "running", "done", "failed", "rejected"]
    stage: str | None = None
    stage_progress: float | None = None  # 0-1 where the stage can tell (diarization)
    message: str | None = None
    steps: list[JobStep]
    queue_position: int | None = None  # 1 = next; only while queued
    worker_online: bool  # the home machine polled in the last few minutes
    worker_last_seen: str | None = None
    video_id: str | None = None  # the YouTube id to open once done
    created_at: str | None = None
    started_at: str | None = None  # when the worker took it
    finished_at: str | None = None


class IngestResponse(BaseModel):
    outcome: Literal["queued", "existing_job", "existing_video", "limited"]
    youtube_video_id: str
    message: str
    job: IngestJob | None = None
    retry_at: str | None = None  # when `limited`: the next reset (also a Retry-After header)
