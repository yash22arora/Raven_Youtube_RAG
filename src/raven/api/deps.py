"""Dependencies the endpoints share: the answerer (real agent or fake)."""

import os
from collections.abc import Callable
from typing import Protocol

from sqlalchemy.orm import Session, sessionmaker

from raven.api.fake import FakeAnswerer
from raven.api.schemas import AskResponse
from raven.db import get_engine


class Answerer(Protocol):
    def ask(
        self,
        question: str,
        video_ids: list[str] | None = None,
        speaker: str | None = None,
        on_stage: Callable[[str], None] | None = None,
        client_hash: str | None = None,
    ) -> AskResponse: ...


class AgentAnswerer:
    """The real agent. One database session and one agent per question, so concurrent requests
    never share state (the teaser map is built once per process)."""

    def ask(
        self,
        question: str,
        video_ids: list[str] | None = None,
        speaker: str | None = None,
        on_stage: Callable[[str], None] | None = None,
        client_hash: str | None = None,
    ) -> AskResponse:
        from raven.answers.factory import build_agent
        from raven.traces import write_trace

        with sessionmaker(bind=get_engine(), expire_on_commit=False)() as session:
            session: Session
            agent, _, _ = build_agent(session, on_stage=on_stage)
            try:
                response = agent.ask(question, video_ids=video_ids, speaker=speaker)
            except Exception as exc:  # trace the failure too, then let the endpoint report it
                session.rollback()
                bare = {"question": question, "video_ids": video_ids, "speaker": speaker}
                write_trace(session, bare, "api", client_hash, error=repr(exc)[:500])
                session.commit()
                raise
            trace = getattr(agent, "last_trace", None)
            if trace is not None:
                write_trace(session, trace, "api", client_hash)
            session.commit()  # keep the trace and the LLM and embedding caches
            return response


def get_answerer() -> Answerer:
    """The agent behind /ask. `RAVEN_FAKE_AGENT=1` forces the fixed fake answer."""
    if os.environ.get("RAVEN_FAKE_AGENT") == "1":
        return FakeAnswerer()
    return AgentAnswerer()
