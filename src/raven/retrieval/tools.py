"""The agent's four tools. All are time-anchored: they take (video, seconds), read the stored
transcript, the merged named turns and the `exchanges` table, and never expose chunk ids (chunk
ids change on every re-chunk).

  search(query, k, video_ids, speaker)    hits with video, title, times, url, speakers, topics, text
  get_exchange(video_id, t)               the question and answer around second t, or None
  get_context(video_id, start, end, pad)  speaker-tagged caption lines around a span
  get_turns(video_id, speaker, start, end)  what one person said, one entry per uninterrupted run

Names: a voice is only ever shown with a name when its attribution is verified or probable
(attribution principle 4, "unknown beats wrong"); every other voice is "unknown" / None.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace

from sqlalchemy import select
from sqlalchemy.orm import Session

from raven.citations import format_timestamp, youtube_timestamp_url
from raven.config import get_settings
from raven.ingest.types import Segment
from raven.models import ExchangeRow, Person, Video, VideoSpeaker
from raven.retrieval.search import CANDIDATES, TeaserIndex, parse_method, retrieve
from raven.retrieval.types import ExchangeView, Hit, SpeakerRef
from raven.speakers.passages import render_passage as render
from raven.speakers.pipeline import _clean_transcript, video_speaker_context
from raven.speakers.turns import Turn, label_segments

Embed = Callable[[list[str]], list[list[float]]]
RAW_LABEL = re.compile(r"^SPEAKER_\d+$")
# `search(speaker=...)` keeps a chunk when that person speaks at least this share of its speech
# OR at least this many seconds of it: enough to be their own words, not a passing "hmm".
# Was "more than half" until retrieval Exp 3: an answer chunk also holds the other person's
# question, so the answerer often has 45-50% of it (Nikhil answering Ranbir: 0.45).
SPEAKER_MIN_SHARE = 0.3
SPEAKER_MIN_SECONDS = 15.0


def _norm(name: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", name.lower()))


def name_matches(query: str, name: str) -> bool:
    """'badshah' matches 'Badshah'; 'nikhil' matches 'Nikhil Kamath'; 'kamath nikhil' too."""
    q, n = _norm(query), _norm(name)
    return bool(q) and (q == n or set(q.split()) <= set(n.split()))


@dataclass
class VideoContext:
    """Everything the tools need about one video, loaded once."""

    video: Video
    segments: list[Segment]
    turns: list[Turn]  # smoothed speech turns, raw labels
    names: dict[str, str]  # label -> person name, only for labels that may be shown
    people: dict[str, SpeakerRef]  # name -> attribution and role
    _labels: list[str | None] | None = field(default=None, repr=False)

    @property
    def youtube_id(self) -> str:
        return self.video.youtube_video_id

    def labels(self) -> list[str | None]:
        """One person name per segment; None for an unnamed voice or silence."""
        if self._labels is None:
            raw = label_segments(self.segments, self.turns)
            self._labels = [self.names.get(label) if label else None for label in raw]
        return self._labels

    def person_turns(self) -> list[tuple[float, float, str | None]]:
        return [(t.start, t.end, self.names.get(t.label)) for t in self.turns]


def load_context(session: Session, youtube_id: str) -> VideoContext | None:
    video = session.scalar(select(Video).where(Video.youtube_video_id == youtube_id))
    if video is None:
        return None
    segments = _clean_transcript(session, video)
    context = video_speaker_context(session, video.id)
    turns, names = context if context is not None else ([], {})
    people: dict[str, SpeakerRef] = {}
    rank = {"verified": 2, "probable": 1}
    for row in session.scalars(select(VideoSpeaker).where(VideoSpeaker.video_id == video.id)):
        if row.person is None or row.attribution not in rank:
            continue
        old = people.get(row.person.name)
        if old is None or rank[row.attribution] > rank[old.attribution]:
            role = row.role if row.role not in (None, "none", "unknown") else None
            people[row.person.name] = SpeakerRef(row.person.name, row.attribution, role)
    return VideoContext(video, segments, turns, names, people)


def _lines(ctx: VideoContext, start: float, end: float) -> tuple[list[Segment], list[str | None]]:
    keep = [i for i, s in enumerate(ctx.segments) if s.end > start and s.start < end]
    labels = ctx.labels()
    return [ctx.segments[i] for i in keep], [labels[i] for i in keep]


# ---------------------------------------------------------------- get_context


@dataclass(frozen=True)
class ContextView:
    video_id: str
    start: float
    end: float
    header: str
    lines: list[str]  # "[Name] words" ("[unknown]" for an unnamed voice)

    @property
    def text(self) -> str:
        return "\n".join([self.header, *self.lines]) if self.lines else ""


def get_context(
    session: Session, video_id: str, start: float, end: float, pad: float = 30.0
) -> ContextView | None:
    ctx = load_context(session, video_id)
    return None if ctx is None else context_from(ctx, start, end, pad)


def context_from(ctx: VideoContext, start: float, end: float, pad: float = 30.0) -> ContextView:
    lo, hi = max(0.0, start - pad), end + pad
    segments, labels = _lines(ctx, lo, hi)
    passage = render(segments, labels)
    first = segments[0].start if segments else lo
    last = segments[-1].end if segments else hi
    return ContextView(ctx.youtube_id, first, last, passage.header, passage.lines)


# ---------------------------------------------------------------- get_exchange


def _shown(name: str) -> str | None:
    return None if RAW_LABEL.match(name) else name


def get_exchange(session: Session, video_id: str, t: float) -> ExchangeView | None:
    ctx = load_context(session, video_id)
    return None if ctx is None else exchange_from(session, ctx, t)


def _view(ctx: VideoContext, row: ExchangeRow) -> ExchangeView:
    q_seg, q_lab = _lines(ctx, row.question_start, row.question_end)
    a_seg, a_lab = _lines(ctx, row.question_end, row.end_seconds)
    return ExchangeView(
        video_id=ctx.youtube_id,
        start=row.start_seconds,
        end=row.end_seconds,
        question_start=row.question_start,
        question_end=row.question_end,
        asker=_shown(row.asker) if row.asker in ctx.people else None,
        answerers=tuple(a for a in row.answerers if a in ctx.people),
        kind=row.kind,
        question_text="\n".join(render(q_seg, q_lab).lines),
        answer_text="\n".join(render(a_seg, a_lab).lines),
    )


def exchange_from(session: Session, ctx: VideoContext, t: float) -> ExchangeView | None:
    row = session.scalars(
        select(ExchangeRow)
        .where(
            ExchangeRow.video_id == ctx.video.id,
            ExchangeRow.start_seconds <= t,
            ExchangeRow.end_seconds > t,
        )
        # exchanges should not overlap; if they do, the one that began last
        .order_by(ExchangeRow.start_seconds.desc(), ExchangeRow.id)
    ).first()
    return None if row is None else _view(ctx, row)


def exchanges_in(
    session: Session, ctx: VideoContext, start: float, end: float
) -> list[ExchangeView]:
    """Every stored exchange that overlaps [start, end], in time order."""
    rows = session.scalars(
        select(ExchangeRow)
        .where(
            ExchangeRow.video_id == ctx.video.id,
            ExchangeRow.start_seconds < end,
            ExchangeRow.end_seconds > start,
        )
        .order_by(ExchangeRow.start_seconds, ExchangeRow.id)
    )
    return [_view(ctx, row) for row in rows]


# ---------------------------------------------------------------- get_turns


@dataclass(frozen=True)
class TurnText:
    video_id: str
    speaker: str
    start: float
    end: float
    text: str


def get_turns(
    session: Session,
    video_id: str,
    speaker: str,
    start: float | None = None,
    end: float | None = None,
) -> list[TurnText]:
    """What `speaker` said, one entry per uninterrupted run of their caption lines, in time
    order. Only a named person (verified / probable) can be asked for."""
    ctx = load_context(session, video_id)
    if ctx is None:
        return []
    who = {n for n in ctx.people if name_matches(speaker, n)}
    labels = ctx.labels()
    runs: list[list] = []  # [name, start, end, [texts]]
    for seg, name in zip(ctx.segments, labels, strict=True):
        if name not in who:
            runs.append([None, 0, 0, []])  # a break: someone else (or nobody) spoke
            continue
        if runs and runs[-1][0] == name:
            runs[-1][2] = seg.end
            runs[-1][3].append(seg.text.strip())
        else:
            runs.append([name, seg.start, seg.end, [seg.text.strip()]])
    lo = float("-inf") if start is None else start
    hi = float("inf") if end is None else end
    return [
        TurnText(ctx.youtube_id, name, s, e, " ".join(texts))
        for name, s, e, texts in runs
        if name is not None and e > lo and s < hi
    ]


# ---------------------------------------------------------------- search


@dataclass(frozen=True)
class SearchResult:
    video_id: str
    video_title: str
    channel: str
    start: float
    end: float
    url: str
    timestamp_label: str
    speakers: tuple[SpeakerRef, ...]
    topics: tuple[str, ...]
    text: str
    score: float


def speaker_seconds(ctx: VideoContext, hit: Hit, who: set[str]) -> tuple[float, float]:
    """(seconds the people in `who` speak inside the chunk, all speech seconds inside it)."""
    mine = total = 0.0
    for start, end, name in ctx.person_turns():
        seconds = max(0.0, min(end, hit.end) - max(start, hit.start))
        total += seconds
        if name in who:
            mine += seconds
    return mine, total


def speaker_share(ctx: VideoContext, hit: Hit, who: set[str]) -> float:
    """Share of the speech seconds inside the chunk that belong to the people in `who`."""
    mine, total = speaker_seconds(ctx, hit, who)
    return mine / total if total else 0.0


def speaks_enough(ctx: VideoContext, hit: Hit, who: set[str]) -> bool:
    """The speaker filter's rule: a real share of the chunk, or a real stretch of speech."""
    mine, total = speaker_seconds(ctx, hit, who)
    return mine > 0 and (mine >= SPEAKER_MIN_SECONDS or mine / total >= SPEAKER_MIN_SHARE)


def named_people(session: Session, speaker: str) -> list[str]:
    """Every person name matching `speaker` that is shown somewhere (verified / probable)."""
    rows = session.execute(
        select(Person.name)
        .join(VideoSpeaker, VideoSpeaker.person_id == Person.id)
        .where(VideoSpeaker.attribution.in_(("verified", "probable")))
        .distinct()
    ).scalars()
    return sorted(n for n in rows if name_matches(speaker, n))


def without_names(query: str, names: Sequence[str]) -> str:
    """The query minus the filtered person's name: the name is in the filter, not in what they
    said, so it only adds noise to the text match ("Nikhil Kamath marriage views" -> "marriage
    views"). Falls back to the query if nothing would be left."""
    drop = {w for n in names for w in _norm(n).split()}
    kept = [
        w for w in re.findall(r"[^\W_]+(?:'s)?", query) if _norm(re.sub(r"'s$", "", w)) not in drop
    ]
    return " ".join(kept) or query


def search(
    session: Session,
    query: str,
    embed: Embed,
    k: int = 8,
    video_ids: Sequence[str] | None = None,
    speaker: str | None = None,
    teaser_index: TeaserIndex | None = None,
    method: str | None = None,
    reranker: Callable[[str, Sequence[Hit]], list[Hit]] | None = None,
) -> list[SearchResult]:
    """Search every video (or `video_ids`) with the configured retrieval method.

    `speaker`: only chunks where that person really speaks (`speaks_enough`); only verified /
    probable names match. Order: both legs search that person's tagged chunks only (SQL), the
    share rule drops chunks where they barely speak, THEN the reranker orders what is left.
    """
    settings = get_settings()
    parsed = parse_method(method or settings.retrieval_method)
    names: list[str] = []
    text_query = query
    if speaker:
        names = named_people(session, speaker)
        if not names:
            return []
        text_query = without_names(query, names)
    vector = embed([text_query])[0] if parsed.needs_dense else None
    hits = retrieve(
        session,
        text_query,
        vector,
        replace(parsed, rerank=False) if speaker else parsed,
        k=CANDIDATES if speaker else k,
        video_ids=video_ids,
        teaser_index=teaser_index,
        reranker=None if speaker else reranker,
        speakers=names or None,
    )
    contexts: dict[str, VideoContext | None] = {}

    def context(video_id: str) -> VideoContext | None:
        if video_id not in contexts:
            contexts[video_id] = load_context(session, video_id)
        return contexts[video_id]

    if speaker:
        kept = []
        for hit in hits:
            ctx = context(hit.video_id)
            who = {n for n in ctx.people if name_matches(speaker, n)} if ctx else set()
            if who and speaks_enough(ctx, hit, who):
                kept.append(hit)
        hits = reranker(query, kept) if parsed.rerank and reranker is not None else kept
    results: list[SearchResult] = []
    for hit in hits:
        ctx = context(hit.video_id)
        if ctx is None:
            continue
        results.append(
            SearchResult(
                video_id=hit.video_id,
                video_title=ctx.video.title,
                channel=ctx.video.channel.name,
                start=hit.start,
                end=hit.end,
                url=youtube_timestamp_url(hit.video_id, hit.start),
                timestamp_label=format_timestamp(hit.start),
                speakers=tuple(ctx.people[n] for n in hit.speakers if n in ctx.people),
                topics=hit.topics,
                text=hit.text,
                score=hit.score,
            )
        )
        if len(results) >= k:
            break
    return results
