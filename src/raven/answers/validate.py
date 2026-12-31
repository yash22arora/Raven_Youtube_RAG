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

import re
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
    # one name per segment; None = unnamed voice or silence
    speakers: list[str | None]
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


_TAG = re.compile(r"\[[^\]]*\]")  # [music], [applause]
_PUNCT = re.compile(r"[^\w\s]")  # also strips the ">>" speaker-change marker
_SPACE = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    """Lowercase; remove [music]-style tags, ">>" and punctuation; collapse whitespace.

    Tags go first: once the brackets are gone, "[music]" would survive as the word "music".
    """
    text = _TAG.sub(" ", text.lower())
    return _SPACE.sub(" ", _PUNCT.sub("", text)).strip()


def quote_holders(quote: str, lines: list[str]) -> list[int] | None:
    """Indices of the lines that hold `quote`, or None if it is not there as whole words.

    `lines` are already normalised, in time order. They are joined with single spaces, each
    line's character range is remembered, and the lines whose range overlaps the match are the
    holders. A quote inside one line gives one index; across a speaker change, two or more.
    Empty lines (a lone [music] tag) hold nothing. If the quote occurs more than once, the first
    occurrence wins; narrow `lines` to the cited span first.
    """
    quote = normalize_text(quote)
    if not quote:
        return None
    text = ""
    ranges: list[tuple[int, int]] = []
    for line in lines:
        if line and text:
            text += " "
        ranges.append((len(text), len(text) + len(line)))
        text += line
    at = f" {text} ".find(f" {quote} ")  # padded, so only whole words match
    if at < 0:
        return None
    q_end = at + len(quote)
    return [i for i, (a, b) in enumerate(ranges) if b > a and a < q_end and b > at]


_RANK = {"verified": 2, "probable": 1}  # anything else (unknown, missing) ranks 0


def validate(
    claims: list[Claim], evidence: list[Evidence], tolerance: float = 2.0
) -> list[ClaimVerdict]:
    """One verdict per claim, in the same order; `ok` is True exactly when `issues` is empty."""
    # Index once per call, not once per citation. Several tool calls can read the same lines, so
    # caption lines are deduplicated by time; each keeps its normalised text and its speaker.
    spans: dict[str, list[tuple[float, float]]] = {}
    captions: dict[str, dict[tuple[float, float], tuple[str, str | None]]] = {}
    attribution: dict[str, dict[str, str]] = {}
    leading: dict[str, list[ExchangeView]] = {}
    for e in evidence:
        spans.setdefault(e.video_id, []).append((e.start, e.end))
        lines = captions.setdefault(e.video_id, {})
        for seg, who in zip(e.segments, e.speakers, strict=True):
            lines.setdefault((seg.start, seg.end), (normalize_text(seg.text), who))
        known = attribution.setdefault(e.video_id, {})
        for name, status in e.attribution.items():  # keep the strongest status seen
            if _RANK.get(status, 0) >= _RANK.get(known.get(name, ""), 0):
                known[name] = status
        leading.setdefault(e.video_id, []).extend(x for x in e.exchanges if x.kind == "leading")
    ordered = {v: sorted(d.items()) for v, d in captions.items()}

    verdicts = []
    for claim in claims:
        issues: list[Issue] = []

        if not claim.citations:  # V1
            issues.append(Issue("V1", "no citation"))

        for c in claim.citations:
            # V2: the citation overlaps an evidence span of its video, widened by `tolerance`
            if not any(
                c.start <= end + tolerance and c.end >= start - tolerance
                for start, end in spans.get(c.video_id, ())
            ):
                issues.append(
                    Issue(
                        "V2",
                        f"{c.video_id} {c.start:.1f}-{c.end:.1f}s overlaps no retrieved evidence",
                    )
                )

            # V5: a credited name must be verified or probable (unknown beats wrong)
            if c.speaker is not None:
                status = attribution.get(c.video_id, {}).get(c.speaker, "unknown")
                if status not in _RANK:
                    issues.append(Issue("V5", f"{c.speaker!r} is {status}, not shown by name"))

            if c.quote is None:
                continue

            # V3: the quote is a contiguous run of whole words in the cited captions
            cited = [
                (start, end, text, who)
                for (start, end), (text, who) in ordered.get(c.video_id, ())
                if start <= c.end + tolerance and end >= c.start - tolerance
            ]
            held = quote_holders(c.quote, [text for _, _, text, _ in cited])
            if held is None:
                issues.append(
                    Issue("V3", f"quote not found in the cited captions: {c.quote[:80]!r}")
                )
                continue  # V4 and V6 need to know where the quote sits

            # V4: every line that holds the quote is labelled with the credited speaker
            if c.speaker is not None:
                owners = {cited[i][3] for i in held}
                if owners != {c.speaker}:
                    named = sorted(o or "an unnamed voice" for o in owners)
                    issues.append(Issue("V4", f"quote sits in lines said by {', '.join(named)}"))

                # V6: in a leading exchange the question is the asker's, never the answerer's
                for x in leading.get(c.video_id, ()):
                    if c.speaker in x.answerers and any(
                        x.question_start <= (cited[i][0] + cited[i][1]) / 2 <= x.question_end
                        for i in held
                    ):
                        issues.append(
                            Issue("V6", f"words from the leading question, asked by {x.asker}")
                        )
                        break

        verdicts.append(ClaimVerdict(claim.id, ok=not issues, issues=issues))
    return verdicts
