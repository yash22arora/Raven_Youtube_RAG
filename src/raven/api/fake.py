"""A fixed, realistic answer for the API contract: no model, no retrieval.

Built from a real annotated episode (Raj Shamani x Bhavesh Jain, `YRCwfsryyLg`, the CIBIL-myth
exchange at 14:43-15:34). Used by tests, by `RAVEN_FAKE_AGENT=1`, and by the UI while the real
agent is not wired in. It abstains when the question has no CIBIL / credit word, so the UI can
show both states.
"""

from collections.abc import Callable

from raven.api.schemas import (
    AskResponse,
    Citation,
    Claim,
    Speaker,
    Usage,
    Validation,
)
from raven.citations import format_timestamp, youtube_timestamp_url

VIDEO_ID = "YRCwfsryyLg"
TITLE = "How Credit Scores Shape Your Financial Future | Bhavesh Jain | FO606 Raj Shamani"
CHANNEL = "Raj Shamani"

RAJ = Speaker(name="Raj Shamani", attribution="verified", role="host")
BHAVESH = Speaker(name="Bhavesh Jain", attribution="verified", role="guest")


def _citation(
    cid: int, start: float, end: float, speaker: Speaker, quote: str | None, excerpt: str
) -> Citation:
    return Citation(
        id=cid,
        video_id=VIDEO_ID,
        video_title=TITLE,
        channel=CHANNEL,
        start=start,
        end=end,
        url=youtube_timestamp_url(VIDEO_ID, start),
        timestamp_label=format_timestamp(start),
        speaker=speaker,
        quote=quote,
        excerpt=excerpt,
    )


def fake_response(question: str) -> AskResponse:
    usage = Usage(
        model="gpt-4.1-mini", input_tokens=2310, output_tokens=240, cost_usd=0.0013, latency_ms=2840
    )
    if not any(w in question.lower() for w in ("cibil", "credit", "score")):
        return AskResponse(
            answer_id="fake-abstained",
            question=question,
            status="abstained",
            answer="This isn't discussed in the episodes I have.",
            claims=[],
            citations=[],
            validation=Validation(status="skipped"),
            usage=usage,
        )
    citations = [
        _citation(
            1,
            883.9,
            896.8,
            RAJ,
            "Do you think checking CIBIL scores actually reduces your CIBIL score?",
            "[Raj Shamani] CIBIL score, just a very out of the blue question. Do you think "
            "checking CIBIL scores actually reduces your CIBIL score? That That's a myth out "
            "there. Is it a myth or truth?",
        ),
        _citation(
            2,
            896.8,
            904.8,
            BHAVESH,
            "It's very similar to you saying that I am checking my weight every day and hence "
            "my weight will increase or decrease.",
            "[Bhavesh Jain] Okay. It's very similar to you saying that I am checking my weight "
            "every day and hence my weight will increase or decrease.",
        ),
        _citation(
            3,
            907.7,
            934.2,
            BHAVESH,
            "checking your own CIBIL score regularly have no impact",
            "[Bhavesh Jain] It does not happen that way. Okay. Checking your own CIBIL score "
            "means checking your own financial health. So it doesn't affect my credit score at "
            "all, right? No, it doesn't. But you apply to multiple institutions for a loan, "
            "then it's a different perspective. But checking your own bank balances, checking "
            "your own investments or checking your own CIBIL score regularly have no impact.",
        ),
    ]
    claims = [
        Claim(
            id=1,
            text="Raj Shamani asked whether checking your own CIBIL score reduces it.",
            citation_ids=[1],
        ),
        Claim(
            id=2,
            text="Bhavesh Jain said it is a myth, comparing it to weighing yourself every day "
            "and expecting your weight to change.",
            citation_ids=[2],
        ),
        Claim(
            id=3,
            text="Bhavesh Jain said checking your own score has no impact, but applying to "
            "many lenders for a loan is a different matter.",
            citation_ids=[3],
        ),
    ]
    answer = (
        "No, checking your own CIBIL score does not lower it. Raj Shamani asked whether it "
        "does [1]. Bhavesh Jain called it a myth and compared it to weighing yourself every "
        "day and expecting your weight to change [2]. He said checking your own score "
        "regularly has no impact, while applying to many lenders for a loan is different [3]."
    )
    return AskResponse(
        answer_id="fake-answered",
        question=question,
        status="answered",
        answer=answer,
        claims=claims,
        citations=citations,
        validation=Validation(status="skipped"),
        usage=usage,
    )


class FakeAnswerer:
    """Same shape as the real agent (`raven.api.deps.Answerer`)."""

    def ask(
        self,
        question: str,
        video_ids: list[str] | None = None,
        speaker: str | None = None,
        on_stage: Callable[[str], None] | None = None,
        client_hash: str | None = None,
    ) -> AskResponse:
        for stage in ("planning", "searching", "reading", "drafting", "validating"):
            if on_stage:
                on_stage(stage)
        return fake_response(question)
