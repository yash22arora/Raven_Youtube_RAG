"""Rate limits for the live demo (MVP launch L3; decided by Yash, 1 Jan 2027).

- **Questions:** 10 per IP per day. Only questions that cost money count: one answered entirely
  from the caches (e.g. a brief's suggested question, already pre-answered) costs nothing. Once
  an IP is at its limit, every question waits for the reset, since a question can't be known
  to be free before it runs.
- **New videos:** 1 per IP per day and 5 a day for everyone (enforced in `raven.jobs.submit`).
- **Spend cap:** $1 a day for everything together (answers from `traces`, briefs from
  `episode_briefs`). Past it, the demo "rests" until the reset: no questions, no new videos.
- The day resets at midnight in `limits_timezone` (IST). The IP is only ever a salted hash.

`RATE_LIMITS_ENABLED=false` turns all of this off (local development).
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from raven.config import get_settings
from raven.jobs import day_start, jobs_since, next_reset
from raven.models import EpisodeBrief, Trace


@dataclass
class Verdict:
    allowed: bool
    status: int = 200  # 429 over the IP's limit, 503 over the daily spend cap
    message: str = ""
    retry_at: datetime | None = None


ALLOWED = Verdict(True)


def spend_today(session: Session, now: datetime | None = None) -> float:
    since = day_start(now)
    answers = session.scalar(
        select(func.coalesce(func.sum(Trace.cost_usd), 0.0)).where(Trace.created_at >= since)
    )
    briefs = session.scalar(
        select(func.coalesce(func.sum(EpisodeBrief.cost_usd), 0.0)).where(
            EpisodeBrief.created_at >= since
        )
    )
    return float(answers or 0.0) + float(briefs or 0.0)


def paid_questions_today(session: Session, client_hash: str, now: datetime | None = None) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(Trace)
            .where(
                Trace.client_hash == client_hash,
                Trace.created_at >= day_start(now),
                Trace.cost_usd > 0,
            )
        )
        or 0
    )


def resting(now: datetime | None = None) -> Verdict:
    return Verdict(
        False,
        503,
        "Raven has used its budget for today and is resting. It's back after midnight IST.",
        next_reset(now),
    )


def check_question(
    session: Session, client_hash: str | None, now: datetime | None = None
) -> Verdict:
    s = get_settings()
    if not s.rate_limits_enabled:
        return ALLOWED
    if spend_today(session, now) >= s.daily_spend_cap_usd:
        return resting(now)
    if client_hash and paid_questions_today(session, client_hash, now) >= s.questions_per_ip_day:
        return Verdict(
            False,
            429,
            f"You've asked {s.questions_per_ip_day} questions today, the daily limit. "
            "Suggested questions and earlier answers are free, once the limit resets.",
            next_reset(now),
        )
    return ALLOWED


def check_new_video(session: Session, now: datetime | None = None) -> Verdict:
    """Only the spend cap: the per-IP and everyone-together video limits live in jobs.submit."""
    s = get_settings()
    if s.rate_limits_enabled and spend_today(session, now) >= s.daily_spend_cap_usd:
        return resting(now)
    return ALLOWED


def usage(session: Session, client_hash: str | None, now: datetime | None = None) -> dict:
    """What the UI can show: questions and new videos left today, and when it resets."""
    s = get_settings()
    asked = paid_questions_today(session, client_hash, now) if client_hash else 0
    added = jobs_since(session, day_start(now), client_hash) if client_hash else 0
    return {
        "enabled": s.rate_limits_enabled,
        "questions_per_day": s.questions_per_ip_day,
        "questions_left": max(0, s.questions_per_ip_day - asked),
        "new_videos_per_day": s.new_videos_per_ip_day,
        "new_videos_left": max(0, s.new_videos_per_ip_day - added),
        "resting": s.rate_limits_enabled and spend_today(session, now) >= s.daily_spend_cap_usd,
        "resets_at": next_reset(now).isoformat(),
    }


class Limiter:
    """The API's view of the limits; each check opens its own short session."""

    def __init__(self, sessions: Callable[[], AbstractContextManager[Session]]) -> None:
        self.sessions = sessions

    def question(self, client_hash: str | None) -> Verdict:
        if not get_settings().rate_limits_enabled:
            return ALLOWED
        with self.sessions() as session:
            return check_question(session, client_hash)

    def new_video(self) -> Verdict:
        if not get_settings().rate_limits_enabled:
            return ALLOWED
        with self.sessions() as session:
            return check_new_video(session)

    def usage(self, client_hash: str | None) -> dict:
        with self.sessions() as session:
            return usage(session, client_hash)


class NoLimits(Limiter):
    """Everything allowed (API tests that aren't about limits)."""

    def __init__(self) -> None:
        pass

    def question(self, client_hash: str | None) -> Verdict:
        return ALLOWED

    def new_video(self) -> Verdict:
        return ALLOWED

    def usage(self, client_hash: str | None) -> dict:
        return {"enabled": False}
