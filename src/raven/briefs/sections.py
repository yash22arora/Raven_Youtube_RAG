"""Cut an episode into sections the brief reads one at a time (pure, no DB, no network).

Rules (the tests check each one):

  S1. With 2+ chapters, each chapter is a section; a chapter longer than `max_len` is split
      into pieces of about `target` seconds at chunk boundaries; one shorter than `min_len`
      joins the next (the last joins the previous).
  S2. Without chapters, the episode is cut into windows of about `target` seconds at chunk
      boundaries.
  S3. No more than `max_sections`: past that, the target grows so the whole episode still fits
      (a 3-hour episode gets longer sections, not a truncated brief).
  S4. Teaser lines (the cold-open montage, retrieval.dedupe) are never read: `drop_ranges`
      removes them, and a section left with too little speech is skipped by the builder.
"""

from collections.abc import Sequence
from dataclasses import dataclass

TARGET_SECONDS = 480.0
MAX_SECONDS = 900.0
MIN_SECONDS = 60.0
MAX_SECTIONS = 24


@dataclass(frozen=True, slots=True)
class Section:
    start: float
    end: float
    title: str | None = None  # the chapter title, when the section comes from one


def split_span(start: float, end: float, bounds: Sequence[float], target: float) -> list[tuple]:
    """[start, end] cut into pieces of about `target` seconds, each cut at the chunk boundary
    nearest the goal (or at the goal itself when no boundary is in reach)."""
    cuts = [start]
    t = start
    while end - t > target * 1.5:
        goal = t + target
        near = [b for b in bounds if t + target * 0.5 < b < min(end, t + target * 1.5)]
        cut = min(near, key=lambda b: abs(b - goal)) if near else goal
        cuts.append(cut)
        t = cut
    cuts.append(end)
    return list(zip(cuts, cuts[1:], strict=False))


def make_sections(
    start: float,
    end: float,
    chapters: Sequence[dict] | None,
    bounds: Sequence[float],
    target: float = TARGET_SECONDS,
    max_len: float = MAX_SECONDS,
    min_len: float = MIN_SECONDS,
    max_sections: int = MAX_SECTIONS,
) -> list[Section]:
    if end <= start:
        return []
    target = max(target, (end - start) / max_sections)  # S3
    max_len = max(max_len, target * 1.5)
    chapters = sorted(
        (c for c in chapters or [] if float(c.get("start", 0.0)) < end),
        key=lambda c: float(c["start"]),
    )
    if len(chapters) < 2:  # S2
        return [Section(s, e) for s, e in split_span(start, end, bounds, target)]

    spans: list[list] = []  # [start, end, title]
    for i, c in enumerate(chapters):
        c_start = max(start, float(c["start"]))
        c_end = float(chapters[i + 1]["start"]) if i + 1 < len(chapters) else end
        c_end = min(c_end, end)
        if c_end > c_start:
            spans.append([c_start, c_end, str(c.get("title") or "").strip() or None])
    merged: list[list] = []  # S1: short chapters join the next one
    carry: list | None = None
    for span in spans:
        if carry is not None:
            span = [carry[0], span[1], span[2] or carry[2]]
            carry = None
        if span[1] - span[0] < min_len:
            carry = span
        else:
            merged.append(span)
    if carry is not None:
        if merged:
            merged[-1][1] = carry[1]
        else:
            merged.append(carry)

    sections: list[Section] = []
    for s, e, title in merged:
        if e - s > max_len:
            sections += [Section(a, b, title) for a, b in split_span(s, e, bounds, target)]
        else:
            sections.append(Section(s, e, title))
    while len(sections) > max_sections:  # S3 when chapters are many and short: pair them up
        paired = [
            Section(a.start, b.end, a.title)
            for a, b in zip(sections[::2], sections[1::2], strict=False)
        ]
        if len(sections) % 2:
            paired.append(sections[-1])
        sections = paired
    return sections


def drop_ranges(
    items: Sequence, ranges: Sequence[tuple[float, float]], start=lambda x: x.start, end=None
) -> list:
    """Items (segments) that don't overlap any of `ranges` (S4)."""
    end = end or (lambda x: x.end)
    return [x for x in items if not any(end(x) > a and start(x) < b for a, b in ranges)]
