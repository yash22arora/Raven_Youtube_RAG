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
    ) -> AskResponse:
        from raven.answers.factory import build_agent

        with sessionmaker(bind=get_engine(), expire_on_commit=False)() as session:
            session: Session
            agent, _, _ = build_agent(session, on_stage=on_stage)
            response = agent.ask(question, video_ids=video_ids, speaker=speaker)
            session.commit()  # keep the LLM and embedding caches
            return response


def get_answerer() -> Answerer:
    """The agent behind /ask. `RAVEN_FAKE_AGENT=1` forces the fixed fake answer."""
    if os.environ.get("RAVEN_FAKE_AGENT") == "1":
        return FakeAnswerer()
    return AgentAnswerer()
