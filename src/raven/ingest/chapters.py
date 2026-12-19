"""YouTube chapters, parsed from a video's description, used as topic labels for chunks.

Many creators put a chapter list in the description:

    Timestamps
    0:00 Intro
    1:45 - NVIDIA earnings
    12:30 Is it a buy?
    (1:02:10) Q&A

YouTube turns that list into chapters on the progress bar, and they are the best free topic
labels we will ever get: written by the creator, in their own words, with exact times.
Nothing here calls YouTube or an LLM; the descriptions are already in `videos.description`.

Rules (they copy YouTube's own rules, so we see chapters exactly when YouTube shows them; the
tests check each one):

  Timestamps (parse_timestamp)
    T1. "M:SS", "MM:SS", "H:MM:SS" or "HH:MM:SS". Seconds are always two digits and < 60;
        with hours, minutes are two digits and < 60 too. Without hours, minutes can be any
        number of digits ("75:30" is 4530 s). Anything else is not a timestamp.

  Chapter lines (parse_chapters)
    L1. A line is a chapter line when it has exactly ONE timestamp and that timestamp is at
        the start or the end of the line. "Watch 2:30 for NVIDIA" is not a chapter line.
    L2. Before looking, strip whitespace and leading bullets (- – — * • ▶ ► →). A timestamp
        may be wrapped in brackets: (1:30) or [1:30].
    L3. The title is the rest of the line with separators (- – — : | ·) and whitespace
        trimmed from both ends. A line whose title ends up empty is not a chapter line.

  The chapter list
    C1. The list starts at the first chapter line whose time is 0 (0:00). Lines before it are
        ignored.
    C2. After that, each chapter line must be later than the previous one. The list stops at
        the first chapter line that is not (a second list, or a timestamp in a later paragraph).
        Lines that are not chapter lines (blank lines, links, text) are skipped, not a stop.
    C3. A chapter ends where the next one starts; the last one ends at the video's duration.
    C4. The list only counts if it has at least MIN_CHAPTERS chapters and every chapter,
        including the last, is at least MIN_CHAPTER_SECONDS long. Otherwise there are no
        chapters at all (YouTube would not show them either), so return [].

  Topics for a chunk (topics_for_span)
    S1. A chunk gets the title of every chapter its time range overlaps by at least
        min_overlap_seconds, or by the whole chunk when the chunk is shorter than that.
    S2. Titles come most-overlapped first; ties go to the earlier chapter.
    S3. No duplicates: if two chapters share a title, it appears once.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

MIN_CHAPTERS = 3
MIN_CHAPTER_SECONDS = 10.0
MIN_TOPIC_OVERLAP_SECONDS = 3.0

# T1. Two shapes: H:MM:SS (minutes 00-59) or M:SS with any number of minute digits.
_TIMESTAMP = re.compile(r"(?:(\d{1,2}):([0-5]\d)|(\d+)):([0-5]\d)")
# Anything that looks like a timestamp, used to find and count them in a line (L1). The
# lookarounds stop "12:30" from matching inside "112:305".
_TIMESTAMP_LIKE = re.compile(r"(?<![\d:])\d+(?::\d+){1,2}(?![\d:])")
_BULLETS = "-–—*•▶►→ \t"  # L2
_SEPARATORS = "-–—:|· \t"  # L3


@dataclass(frozen=True, slots=True)
class Chapter:
    start: float
    end: float
    title: str

    def to_dict(self) -> dict:
        return {"start": self.start, "end": self.end, "title": self.title}

    @classmethod
    def from_dict(cls, d: dict) -> "Chapter":
        return cls(float(d["start"]), float(d["end"]), str(d["title"]))


def parse_timestamp(text: str) -> float | None:
    """'1:02:03' -> 3723.0, '12:30' -> 750.0; None if `text` is not exactly a timestamp (T1)."""
    m = _TIMESTAMP.fullmatch(text)
    if m is None:
        return None
    hours, minutes_with_hours, minutes, seconds = m.groups()
    if hours is not None:
        return float(int(hours) * 3600 + int(minutes_with_hours) * 60 + int(seconds))
    return float(int(minutes) * 60 + int(seconds))


def _chapter_line(line: str) -> tuple[float, str] | None:
    """(start seconds, title) if `line` is a chapter line (L1-L3), else None."""
    line = line.strip().lstrip(_BULLETS).strip()
    found = _TIMESTAMP_LIKE.findall(line)
    if len(found) != 1:
        return None
    ts = re.escape(found[0])
    # The timestamp, maybe in brackets, must be at the start or the end of the line.
    m = re.match(rf"[(\[]?{ts}[)\]]?", line) or re.search(rf"[(\[]?{ts}[)\]]?$", line)
    if m is None:
        return None
    seconds = parse_timestamp(found[0])
    title = (line[: m.start()] + line[m.end() :]).strip(_SEPARATORS)
    if seconds is None or not title:
        return None
    return seconds, title


def parse_chapters(description: str | None, duration_seconds: float) -> list[Chapter]:
    """The chapter list in `description`, or [] when there isn't a valid one (L1-L3, C1-C4)."""
    starts: list[tuple[float, str]] = []
    for line in (description or "").splitlines():
        hit = _chapter_line(line)
        if hit is None:
            continue  # C2: lines that aren't chapter lines are skipped, not a stop
        if not starts:
            if hit[0] == 0:  # C1: the list starts at 0:00
                starts.append(hit)
        elif hit[0] > starts[-1][0]:
            starts.append(hit)
        else:
            break  # C2: time went backwards or repeated, so the list is over
    if len(starts) < MIN_CHAPTERS:  # C4
        return []
    ends = [start for start, _ in starts[1:]] + [float(duration_seconds)]  # C3
    chapters = [
        Chapter(start, end, title) for (start, title), end in zip(starts, ends, strict=True)
    ]
    if any(c.end - c.start < MIN_CHAPTER_SECONDS for c in chapters):  # C4
        return []
    return chapters


def topics_for_span(
    chapters: Sequence[Chapter],
    start: float,
    end: float,
    min_overlap_seconds: float = MIN_TOPIC_OVERLAP_SECONDS,
) -> list[str]:
    """Chapter titles for a chunk that runs from `start` to `end` seconds (S1-S3)."""
    needed = min(min_overlap_seconds, end - start)  # S1: a short chunk needs all of itself
    hits = []
    for c in chapters:
        overlap = min(end, c.end) - max(start, c.start)
        if overlap > 0 and overlap >= needed:
            hits.append((-overlap, c.start, c.title))  # S2: sort by overlap desc, then start
    titles: list[str] = []
    for _, _, title in sorted(hits):
        if title not in titles:  # S3
            titles.append(title)
    return titles
