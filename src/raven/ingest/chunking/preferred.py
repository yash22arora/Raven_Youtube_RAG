"""Which chunks to use per video: turns_v2 where there are speaker turns, else pause_v1.

Exp 3 (docs/experiments/chunking.md): on podcasts, turn-aware chunks keep to one speaker (purity
about 0.84 vs 0.73 for pause_v1) with fewer tokens. Exp 4: retrieval ties (all three chunkers at
hit@5 0.815, no bootstrap difference), and turns_v2 (turns_v1 + T7, tiny chunks join a neighbour)
removes question chunks carrying another exchange's question and hub chunks, so it is the
default (Yash, 28 Dec). Without a diarization the turns chunkers are only pause rules without
overlap, and pause_v1 won on monologues (Exp 2), so videos without speaker turns keep pause_v1.
Retrieval reads chunks through `preferred_chunks_query`.
"""

from sqlalchemy import Select, and_, or_, select

from raven.models import Diarization, TranscriptChunk

DIARIZED_CHUNKER = "turns_v2"
FALLBACK_CHUNKER = "pause_v1"


def preferred_chunker(diarized: bool) -> str:
    return DIARIZED_CHUNKER if diarized else FALLBACK_CHUNKER


def preferred_chunks_query() -> Select[tuple[TranscriptChunk]]:
    """Every video's preferred chunks: DIARIZED_CHUNKER for diarized videos that have them, else
    pause_v1.

    A diarized video whose DIARIZED_CHUNKER chunks don't exist yet falls back to pause_v1 rather
    than disappearing from search.
    """
    diarized = select(Diarization.video_id)
    with_turns = select(TranscriptChunk.video_id).where(
        TranscriptChunk.chunker == DIARIZED_CHUNKER, TranscriptChunk.video_id.in_(diarized)
    )
    return select(TranscriptChunk).where(
        or_(
            and_(
                TranscriptChunk.chunker == DIARIZED_CHUNKER,
                TranscriptChunk.video_id.in_(diarized),
            ),
            and_(
                TranscriptChunk.chunker == FALLBACK_CHUNKER,
                TranscriptChunk.video_id.not_in(with_turns),
            ),
        )
    )
