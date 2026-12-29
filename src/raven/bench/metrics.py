"""Retrieval metrics for comparing chunkers on the same questions.

The problem these solve
-----------------------
Each chunker cuts a video differently, so "the right chunk" doesn't exist across chunkers. A
golden question therefore stores the answer as TIME RANGES (GoldSpan: video + start/end
seconds), and a chunk counts as relevant when it holds at least MIN_OVERLAP_SECONDS of the
answer. One answer can be spread over several chunks, especially for small chunkers, so every
metric below is defined over ALL the relevant chunks, not just the best one:

  hit_at_k         1 if any relevant chunk is in the top k                  (best case)
  mrr              1 / rank of the first relevant chunk, 0 if none        (best case)
  recall_at_k      relevant chunks in the top k / all relevant chunks this chunker made
  map_at_k         average precision at k: rewards ranking ALL relevant chunks high
  coverage_at_k    share of the answer's seconds inside the top-k chunks (overlaps counted once)
  tokens_at_k      tokens the top k would put into the LLM's context
  coverage_at_budget  coverage using the top chunks that fit in `token_budget` tokens
  speaker_purity   for questions that name who said it: share of the speech inside the relevant
                   top-k chunks that the named person spoke (see speaker_purity below)

Why coverage_at_budget matters: big chunks contain more of everything, so they win hit and
coverage at a fixed k almost for free. Giving every chunker the same number of TOKENS instead
of the same number of chunks is the fair comparison: it's what the LLM actually receives.
"""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass

MIN_OVERLAP_SECONDS = 3.0


@dataclass(frozen=True)
class GoldSpan:
    video_id: str
    start: float
    end: float


@dataclass(frozen=True)
class RankedChunk:
    chunk_id: int
    video_id: str
    start: float
    end: float
    tokens: int


@dataclass(frozen=True)
class QuestionScore:
    relevant_total: int
    hit_at_k: float
    mrr: float
    recall_at_k: float
    map_at_k: float
    coverage_at_k: float
    tokens_at_k: int
    coverage_at_budget: float


def overlap_seconds(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    return max(0.0, min(a_end, b_end) - max(a_start, b_start))


def is_relevant(
    chunk: RankedChunk, gold: Sequence[GoldSpan], min_overlap: float = MIN_OVERLAP_SECONDS
) -> bool:
    """Holds at least `min_overlap` seconds of some answer span (or all of a shorter span)."""
    return any(
        g.video_id == chunk.video_id
        and overlap_seconds(chunk.start, chunk.end, g.start, g.end)
        >= min(min_overlap, g.end - g.start)
        for g in gold
    )


def covered_seconds(chunks: Sequence[RankedChunk], gold: Sequence[GoldSpan]) -> float:
    """Seconds of the gold spans that fall inside the union of `chunks`.

    Chunks from overlapping chunkers share content, so their intervals are merged first:
    the same answer second is never counted twice.
    """
    total = 0.0
    for g in gold:
        pieces = sorted(
            (max(c.start, g.start), min(c.end, g.end))
            for c in chunks
            if c.video_id == g.video_id and overlap_seconds(c.start, c.end, g.start, g.end) > 0
        )
        merged_end = g.start
        for start, end in pieces:
            start = max(start, merged_end)
            if end > start:
                total += end - start
                merged_end = end
    return total


def score_question(
    ranked: Sequence[RankedChunk],
    pool: Sequence[RankedChunk],
    gold: Sequence[GoldSpan],
    k: int = 5,
    token_budget: int = 800,
) -> QuestionScore:
    """Score one question for one chunker.

    ranked  retrieval results, best first (may be longer than k; MRR looks at all of it)
    pool    every chunk this chunker made for the gold video(s): defines how many relevant
            chunks exist, the denominator of recall and MAP
    """
    relevant_total = sum(is_relevant(c, gold) for c in pool)
    if relevant_total == 0:
        raise ValueError("no chunk in the pool overlaps the gold spans: check the time ranges")
    gold_seconds = sum(g.end - g.start for g in gold)
    top = list(ranked[:k])
    flags = [is_relevant(c, gold) for c in ranked]

    first = next((i for i, rel in enumerate(flags) if rel), None)
    mrr = 0.0 if first is None else 1.0 / (first + 1)

    hits_so_far, precision_sum = 0, 0.0
    for i, rel in enumerate(flags[:k]):
        if rel:
            hits_so_far += 1
            precision_sum += hits_so_far / (i + 1)

    budget_chunks, used = [], 0
    for c in ranked:
        if used + c.tokens > token_budget:
            break
        budget_chunks.append(c)
        used += c.tokens

    return QuestionScore(
        relevant_total=relevant_total,
        hit_at_k=1.0 if hits_so_far else 0.0,
        mrr=mrr,
        recall_at_k=hits_so_far / relevant_total,
        map_at_k=precision_sum / min(relevant_total, k),
        coverage_at_k=covered_seconds(top, gold) / gold_seconds,
        tokens_at_k=sum(c.tokens for c in top),
        coverage_at_budget=covered_seconds(budget_chunks, gold) / gold_seconds,
    )


def aggregate(scores: Sequence[QuestionScore]) -> dict[str, float]:
    """Mean of every metric over the questions, plus the question count."""
    if not scores:
        return {"questions": 0}
    rows = [asdict(s) for s in scores]
    result: dict[str, float] = {key: sum(r[key] for r in rows) / len(rows) for key in rows[0]}
    result["questions"] = len(rows)
    return result


# (start, end, speaker name) per video, e.g. the named diarization turns.
SpeakerTurns = Mapping[str, Sequence[tuple[float, float, str]]]


def speaker_purity(
    chunks: Sequence[RankedChunk], turns_by_video: SpeakerTurns, speaker: str
) -> float | None:
    """Share of the spoken seconds inside `chunks` that `speaker` spoke; None if nothing to score.

    Time overlap can't tell a chunk of Badshah talking from a chunk where Badshah says one line
    and someone else talks for a minute; both "contain the answer". Purity can: it is what decides
    whether quoting the chunk would put someone else's words in the named person's mouth.
    Seconds are summed per chunk (a stretch in two retrieved chunks counts twice, as the LLM sees
    it twice) and per speaker (two people talking over each other both count). Silence is ignored.
    """
    named = total = 0.0
    for chunk in chunks:
        for start, end, who in turns_by_video.get(chunk.video_id, ()):
            seconds = overlap_seconds(chunk.start, chunk.end, start, end)
            total += seconds
            if who == speaker:
                named += seconds
    return named / total if total > 0 else None
