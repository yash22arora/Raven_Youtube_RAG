"""Citation validator: is every claim in an answer backed by what the retrieved evidence says?

The agent drafts an answer as claims, each with citations (video, start, end, optionally a
speaker and an exact quote). `validate` checks the draft against the evidence the agent actually
saw, so "grounded" is guaranteed by code, not hoped for. The guide is docs/guides/phase-3.md.

Rules. A claim fails when ANY of these hold for it; `validate` returns EVERY failing rule of a
claim, not just the first:

  V1  The claim has no citation.
  V2  A citation overlaps no evidence span of the same video, allowing `tolerance` seconds of
      slack on each side of the span.
  V3  A citation's quote does not appear in the cited caption text. Both sides are normalised
      first: lowercase; punctuation, `>>` and `[music]`-style tags removed; whitespace collapsed;
      neighbouring caption lines joined into one text.
  V4  A citation credits the quote to a speaker, but the segments that hold the quote are not
      all labelled with that speaker (attribution principle 1: words are credited from the
      diarized turn they sit in). A quote that runs across a speaker change fails.
  V5  A citation credits a name whose attribution is not `verified` or `probable` ("unknown
      beats wrong"). A name missing from `Evidence.attribution` counts as unknown.
  V6  The words are the asker's from the question of a `leading` exchange ("So it doesn't
      affect my credit score at all, right?"), but they are credited to an answerer. The answerer
      only agreed with the framing (attribution principle 3).

Not rules here: whether the claim's meaning follows from the quote (that is the judge's job in
`bench answers`), and whether the evidence was a good choice (that is retrieval).
"""

from dataclasses import dataclass, field

from raven.ingest.types import Segment
from raven.retrieval.types import ExchangeView


@dataclass(frozen=True)
class Citation:
    video_id: str
    start: float
    end: float
    speaker: str | None = None  # the person the quote is credited to, if any
    quote: str | None = None  # exact words copied from the captions, if the claim quotes


@dataclass(frozen=True)
class Claim:
    id: int
    text: str
    citations: list[Citation]


@dataclass(frozen=True)
class Evidence:
    """One stretch of one video the agent actually read (tool results turned into plain data)."""

    video_id: str
    start: float
    end: float
    segments: list[Segment]
    speakers: list[str | None]  # one name per segment; None = unnamed voice or silence
    attribution: dict[str, str]  # name -> "verified" | "probable" | "unknown"
    exchanges: list[ExchangeView] = field(default_factory=list)  # exchanges inside the span


@dataclass(frozen=True)
class Issue:
    code: str  # "V1" .. "V6"
    detail: str


@dataclass(frozen=True)
class ClaimVerdict:
    claim_id: int
    ok: bool
    issues: list[Issue]


def validate(
    claims: list[Claim], evidence: list[Evidence], tolerance: float = 2.0
) -> list[ClaimVerdict]:
    """One verdict per claim, in the same order; `ok` is True exactly when `issues` is empty."""
    # TODO(yash): implement V1-V6 (docs/guides/phase-3.md); tests: pytest -m todo_yash -q
    raise NotImplementedError  # TODO(yash)
