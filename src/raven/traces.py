"""Traces: one row per answered question (MVP launch L2).

What a trace holds (`models.Trace`): who asked (a salted hash of the IP, never the IP), the
question and filters, the outcome (answered / abstained / error, validation status), the model,
tokens, cost and latency, and in `detail` the run itself: the plan, every step with its timing
(searches and their hits, evidence read, draft, validation verdicts, repair), citations and
issues. The agent builds the trace (`Agent.last_trace`); callers store it with `write_trace`.

Traces also count usage for rate limits (L3): `questions_since(client)` and `spend_since()`.
"""

import hashlib
from datetime import UTC, datetime, timedelta
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from raven.config import get_settings
from raven.models import Trace


def hash_client(ip: str | None) -> str | None:
    """Salted SHA-256 of the client IP; None stays None. The raw IP is never stored."""
    if not ip:
        return None
    salt = get_settings().client_hash_salt
    return hashlib.sha256(f"{salt}|{ip}".encode()).hexdigest()


def client_ip(remote: str | None, forwarded_for: str | None) -> str | None:
    """The caller's IP: the first X-Forwarded-For hop when `trust_proxy` is on (we sit behind a
    proxy that sets it), else the socket's peer. Trusting the header without a proxy would let
    anyone pick their own IP and dodge the rate limit."""
    if get_settings().trust_proxy and forwarded_for:
        first = forwarded_for.split(",")[0].strip()
        if first:
            return first
    return remote


def write_trace(
    session: Session,
    trace: dict,
    source: str,
    client_hash: str | None = None,
    error: str | None = None,
) -> Trace:
    """Store one trace built by `Agent.last_trace` (or a bare one for an error)."""
    row = Trace(
        id=trace.get("id") or hashlib.sha256(repr(trace).encode()).hexdigest()[:12],
        source=source,
        client_hash=client_hash,
        question=trace.get("question", ""),
        video_ids=trace.get("video_ids"),
        speaker=trace.get("speaker"),
        status="error" if error else trace.get("status", "error"),
        validation_status=trace.get("validation_status"),
        model=trace.get("model"),
        prompt_version=trace.get("prompt_version"),
        input_tokens=int(trace.get("input_tokens", 0)),
        output_tokens=int(trace.get("output_tokens", 0)),
        cost_usd=float(trace.get("cost_usd", 0.0)),
        latency_ms=int(trace.get("latency_ms", 0)),
        detail={k: trace[k] for k in ("plan", "steps", "citations", "issues") if k in trace},
        error=error,
    )
    session.add(row)
    session.flush()
    return row


def start_of_day(now: datetime | None = None) -> datetime:
    """Midnight UTC today: rate limits reset then."""
    now = now or datetime.now(UTC)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def questions_since(session: Session, client_hash: str, since: datetime) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(Trace)
            .where(Trace.client_hash == client_hash, Trace.created_at >= since)
        )
        or 0
    )


def spend_since(session: Session, since: datetime) -> float:
    return float(
        session.scalar(
            select(func.coalesce(func.sum(Trace.cost_usd), 0.0)).where(Trace.created_at >= since)
        )
        or 0.0
    )


def stats(session: Session, since: datetime) -> dict:
    """Counts, cost and latency of the traces since `since` (for `raven traces stats`)."""
    rows = list(session.scalars(select(Trace).where(Trace.created_at >= since)))
    latencies = sorted(r.latency_ms for r in rows if r.status != "error")
    by_status: dict[str, int] = {}
    by_source: dict[str, int] = {}
    issues: dict[str, int] = {}
    for r in rows:
        by_status[r.status] = by_status.get(r.status, 0) + 1
        by_source[r.source] = by_source.get(r.source, 0) + 1
        for i in (r.detail or {}).get("issues", []):
            issues[i.get("code", "?")] = issues.get(i.get("code", "?"), 0) + 1
    p95 = latencies[min(len(latencies) - 1, int(0.95 * len(latencies)))] if latencies else 0
    return {
        "questions": len(rows),
        "clients": len({r.client_hash for r in rows if r.client_hash}),
        "by_status": by_status,
        "by_source": by_source,
        "cost_usd": round(sum(r.cost_usd for r in rows), 4),
        "latency_ms_p50": int(median(latencies)) if latencies else 0,
        "latency_ms_p95": p95,
        "issues": issues,
    }


def since_hours(hours: float) -> datetime:
    return datetime.now(UTC) - timedelta(hours=hours)
