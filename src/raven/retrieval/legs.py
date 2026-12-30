"""The two retrieval legs, both over each video's preferred chunks (turns_v2 where diarized, else
pause_v1; see `raven.ingest.chunking.preferred`), so one query searches the right chunks of every
video.

bm25   Postgres full-text on `text_search` ('simple' config), ranked with ts_rank_cd. The query is
       an OR of its words minus a small stopword list: AND-ing every word of a natural question
       matches nothing.
dense  exact cosine against the stored embeddings. Exact on purpose: with HNSW plus a WHERE
       clause Postgres can silently return fewer rows than asked (see bench.runner.retrieve).

Both take `speakers`: only chunks whose `speakers` array names one of these people (the
GIN-indexed tag set by diarization / naming, verified and probable names only). The speaker
filter runs here, before ranking, so the candidates are that person's chunks, not the top of
everyone's (retrieval Exp 3).
"""

import re
from collections.abc import Sequence

from sqlalchemy import Select, func, select, text
from sqlalchemy.orm import Session

from raven.ingest.chunking.preferred import preferred_chunks_query
from raven.models import TranscriptChunk, Video
from raven.retrieval.types import Hit

_STOP_TEXT = """
a an and are as at be been but by can could did do does for from had has have he her his how i
if in into is it its me my no not of on or our she should so than that the their them then there
these they this to up us was we were what when where which who whom why will with would you your
about tell say said
"""
STOPWORDS = frozenset(_STOP_TEXT.split())

_TERM = re.compile(r"[^\W_]+", re.UNICODE)


def query_terms(query: str) -> list[str]:
    """Lowercase words of the query without stopwords, each once, in order."""
    seen: dict[str, None] = {}
    for word in _TERM.findall(query.lower()):
        if word not in STOPWORDS:
            seen.setdefault(word, None)
    return list(seen)


def _hit(chunk: TranscriptChunk, youtube_id: str, score: float, rank: int) -> Hit:
    return Hit(
        chunk_id=chunk.id,
        video_id=youtube_id,
        start=chunk.start_seconds,
        end=chunk.end_seconds,
        tokens=chunk.token_count or 0,
        score=float(score),
        rank=rank,
        text=chunk.text,
        topics=tuple(chunk.topics or ()),
        speakers=tuple(chunk.speakers or ()),
    )


def _base(
    chunkers: Sequence[str] | None,
    video_ids: Sequence[str] | None,
    speakers: Sequence[str] | None = None,
) -> Select:
    if chunkers:
        query = select(TranscriptChunk).where(TranscriptChunk.chunker.in_(list(chunkers)))
    else:
        query = preferred_chunks_query()
    query = query.join(Video, Video.id == TranscriptChunk.video_id).add_columns(
        Video.youtube_video_id
    )
    if video_ids:
        query = query.where(Video.youtube_video_id.in_(list(video_ids)))
    if speakers:
        query = query.where(TranscriptChunk.speakers.overlap(list(speakers)))
    return query


def bm25(
    session: Session,
    query: str,
    k: int = 50,
    chunkers: Sequence[str] | None = None,
    video_ids: Sequence[str] | None = None,
    speakers: Sequence[str] | None = None,
) -> list[Hit]:
    """Best `k` chunks by keyword match. `chunkers=None` = each video's preferred chunker."""
    terms = query_terms(query)
    if not terms:
        return []
    tsquery = func.to_tsquery("simple", " | ".join(terms))
    rank = func.ts_rank_cd(TranscriptChunk.text_search, tsquery)
    rows = session.execute(
        _base(chunkers, video_ids, speakers)
        .add_columns(rank.label("score"))
        .where(TranscriptChunk.text_search.op("@@")(tsquery))
        .order_by(rank.desc(), TranscriptChunk.id)
        .limit(k)
    ).all()
    return [_hit(c, vid, score, i) for i, (c, vid, score) in enumerate(rows, start=1)]


def dense(
    session: Session,
    query_vec: Sequence[float],
    k: int = 50,
    chunkers: Sequence[str] | None = None,
    video_ids: Sequence[str] | None = None,
    speakers: Sequence[str] | None = None,
) -> list[Hit]:
    """Nearest `k` chunks by cosine similarity (score = similarity, higher is closer)."""
    session.execute(text("SET LOCAL enable_indexscan = off"))
    session.execute(text("SET LOCAL enable_bitmapscan = off"))
    distance = TranscriptChunk.embedding.cosine_distance(list(query_vec))
    rows = session.execute(
        _base(chunkers, video_ids, speakers)
        .add_columns(distance.label("distance"))
        .where(TranscriptChunk.embedding.is_not(None))
        .order_by(distance, TranscriptChunk.id)
        .limit(k)
    ).all()
    return [_hit(c, vid, 1.0 - float(d), i) for i, (c, vid, d) in enumerate(rows, start=1)]
