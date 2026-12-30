"""Turn what the agent read into `Evidence` for the validator (plumbing, no judging here)."""

from sqlalchemy.orm import Session

from raven.answers.validate import Evidence
from raven.retrieval import tools
from raven.retrieval.tools import VideoContext


def evidence_from_context(
    ctx: VideoContext, start: float, end: float, exchanges: list | None = None
) -> Evidence:
    """The segments overlapping [start, end] of one video, each with its named speaker.

    A voice that may not be named (unknown attribution) has speaker None, so a quote on it can
    never be credited to a name. `attribution` lists the people the video's diarization names.
    """
    keep = [i for i, s in enumerate(ctx.segments) if s.end > start and s.start < end]
    labels = ctx.labels()
    return Evidence(
        video_id=ctx.youtube_id,
        start=start,
        end=end,
        segments=[ctx.segments[i] for i in keep],
        speakers=[labels[i] for i in keep],
        attribution={name: ref.attribution for name, ref in ctx.people.items()},
        exchanges=list(exchanges or []),
    )


def build_evidence(
    session: Session, video_id: str, start: float, end: float, ctx: VideoContext | None = None
) -> Evidence | None:
    """Evidence for one span plus the stored exchanges that overlap it; None if no such video."""
    ctx = ctx or tools.load_context(session, video_id)
    if ctx is None:
        return None
    return evidence_from_context(ctx, start, end, tools.exchanges_in(session, ctx, start, end))
