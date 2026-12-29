"""Turn raw YouTube caption segments into clean segments that are safe to chunk.

Why this step exists: auto-captions are noisy in ways that hurt retrieval.
  * "[Music]" / "[Applause]" / "[संगीत]" tags add tokens that carry no meaning
  * HTML entities ("&amp;", "&#39;") break keyword matching ("s&amp;p" never matches "s&p")
  * "uh" / "um" filler dilutes embeddings
  * rolling auto-captions OVERLAP in time (a line is still on screen when the next starts),
    which would make a chunk's end time later than the next chunk's start

  * auto-captions mark a speaker change with ">>", often in the MIDDLE of a line, so one line
    can hold two people's words (3-14% of lines in the annotated podcasts)

Rules that must hold (the tests check every one):
  1. Start times are never changed and order is never changed, except rule 5.
  2. A segment whose text becomes empty is dropped entirely.
  3. A segment's end may be pulled back so it does not run past the next segment's start
     (only the duration changes, never the start).
  4. Cleaning twice gives the same result as cleaning once (idempotent).
  5. A line is split at each ">>" marker into one segment per part, so each part can get its
     own speaker. A part's start is placed in proportion to the words before it within the
     line, an estimate accurate to about a second, and the line's overall span is kept. A
     leading ">>" is just dropped, and the markers never stay in the text.
"""

import dataclasses
import html
import re
from collections.abc import Sequence

from raven.ingest.types import Segment

# Anything in square brackets: [Music], [Applause], [संगीत], [laughter] ...
BRACKET_TAG = re.compile(r"\[[^\]]*\]")
# Whole-word fillers only: "um" goes, "umbrella" stays. Case-insensitive.
FILLER_WORDS = (
    # Basic hesitation sounds
    "uh",
    "uhh",
    "uhhh",
    "um",
    "umm",
    "ummm",
    "err",
    "errr",
    "ah",
    "ahh",
    "eh",
    "ehh",
    # Thinking / processing sounds
    "hmm",
    "hmmm",
    "hmmmm",
    "mmm",
    "mmmm",
    "mhm",
    "mm-hmm",
    "uh-huh",
    "uh huh",
    "huh",
)
filler_pattern = re.compile(
    r"\b(" + "|".join(re.escape(word) for word in FILLER_WORDS) + r")\b", re.IGNORECASE
)


def clean_text(text: str) -> str:
    """Clean one segment's text.

    Steps, in this order:
      1. decode HTML entities              ("s&amp;p" -> "s&p", "don&#39;t" -> "don't")
      2. remove bracket tags               ("[Music] hello" -> " hello")
      3. remove whole-word filler words    ("so uh nvidia" -> "so  nvidia")
      4. turn newlines into spaces, collapse runs of whitespace, strip the ends

    Keep the original casing: full-text search lowercases on its own, and the answer
    UI should show the creator's words as they were.
    """
    cleaned_text = text
    cleaned_text = html.unescape(cleaned_text)
    cleaned_text = BRACKET_TAG.sub(" ", cleaned_text)
    cleaned_text = filler_pattern.sub("", cleaned_text)
    cleaned_text = " ".join(cleaned_text.split())
    cleaned_text = cleaned_text.strip()

    return cleaned_text


SPEAKER_CHANGE = ">>"


def split_speaker_changes(segment: Segment) -> list[Segment]:
    """One segment per ">>"-separated part, timed by word share (rule 5); empty parts go."""
    if SPEAKER_CHANGE not in segment.text:
        return [segment]
    parts = [p.strip() for p in segment.text.split(SPEAKER_CHANGE)]
    parts = [p for p in parts if p]
    if not parts:
        return []
    words = [len(p.split()) for p in parts]
    total = sum(words)
    out: list[Segment] = []
    before = 0
    for text, n in zip(parts, words, strict=True):
        start = segment.start + segment.duration * before / total
        out.append(Segment(text=text, start=start, duration=segment.duration * n / total))
        before += n
    return out


def clean_segments(segments: Sequence[Segment]) -> list[Segment]:
    """Clean every segment, drop the empty ones, then fix time overlaps.

    Overlap fix: if a segment's end is after the NEXT kept segment's start, shrink its
    duration so it ends exactly where the next one starts. Never change any start.
    Do the overlap fix AFTER dropping empties: the "next" segment is the next one kept.
    """
    cleaned_segments = [
        part
        for segment in segments
        for part in split_speaker_changes(
            dataclasses.replace(segment, text=clean_text(segment.text))
        )
    ]
    # Drop empty segments
    cleaned_segments = [segment for segment in cleaned_segments if segment.text]
    # Fix overlaps
    for i in range(len(cleaned_segments) - 1):
        current_segment = cleaned_segments[i]
        next_segment = cleaned_segments[i + 1]
        if current_segment.start + current_segment.duration > next_segment.start:
            # Adjust the duration to end at the start of the next segment
            new_duration = next_segment.start - current_segment.start
            cleaned_segments[i] = dataclasses.replace(current_segment, duration=new_duration)
    return cleaned_segments
