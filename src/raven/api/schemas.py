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
