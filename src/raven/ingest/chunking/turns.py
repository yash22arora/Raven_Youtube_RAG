"""turns_v1 / turns_v2: chunks that follow who is speaking.

pause_v1 cuts at pauses and token limits, so one chunk can hold the end of one interview and the
start of another, and a host's question often lands in a different chunk from its answer
(docs/experiments, PLAN step 2e). turns_v1 adds the speakers:

    T1. Every caption segment gets a speaker (raven.speakers.turns.label_segments, done by the
        caller); a segment with none takes the previous segment's speaker (the first ones take
        the next speaker). No speakers at all = one speaker: plain pause rules.
    T2. Runs: consecutive segments of one speaker. A run of at most INTERJECTION_SECONDS between
        two runs of the same other speaker is absorbed into them ("Hm.", "Right.").
    T3. A speaker change ends a chunk, with one exception: a host question (a host run of at most
        MAX_QUESTION_SECONDS followed by someone else) shares a chunk with the start of its answer.
    T4. Inside a run (or question + answer), chunks are cut with the pause_v1 rules (same token
        limit and pauses) but without overlap: chunks never repeat text.
    T5. Every later chunk of the same exchange (the rest of the answer, other answerers before the
        host speaks again) gets `context = "Q (<host>): <question>"`: it is embedded with the
        chunk so a search phrased like the question finds every part of the answer, but it is
        never shown or quoted. The question is cut to QUESTION_CONTEXT_WORDS words.
    T6. Role voices (narrators) are speakers like any other for cutting, but never hosts and never
        part of an exchange.
    T3'. With `questions` (the video's stored exchanges: question span + asker, step 2f), the
        question is whichever run ends with one of those questions (matched by time), whoever
        asked: a guest's
        question to the host binds to the host's answer, and the exchange stays open until
        the asker speaks again. Context reads "Q (<asker>): ...". An empty list means no
        questions here (no host fallback); None falls back to the host rule of T3.

    T7 (turns_v2 only, `min_tokens`). A chunk under `min_tokens` doesn't stand alone: it joins
        the next chunk when no hard gap separates them and the result fits in max_tokens +
        min_tokens, else the previous one. The joined chunk keeps the context of the chunk that
        was not tiny (none if that context only repeats the tiny chunk's own question).
        Why (chunking Exp 4): 3-5 s chunks holding only a question ("What do you think about
        relationships?") outranked real answers for unrelated queries, scored hollow hits, and
        could carry the previous host question as their context; joined forward, a guest's
        question lands with the host's answer.

The host comes from raven.speakers.exchanges.pick_host (channel name, else who hands the floor
over most) unless the caller passes one.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from raven.ingest.chunking.pause import PauseChunker
from raven.ingest.types import Chunk, Segment, TokenCounter, build_chunks, word_count
from raven.speakers.exchanges import Run, is_role, pick_host

INTERJECTION_SECONDS = 1.5
MAX_QUESTION_SECONDS = 45.0
QUESTION_CONTEXT_WORDS = 60


@dataclass(frozen=True, slots=True)
class _Run:
    first: int  # segment indices, inclusive
    last: int
    speaker: str


@dataclass
class TurnsChunker:
    max_tokens: int = 250
    pause_seconds: float = 1.0
    hard_gap_seconds: float = 8.0
    interjection_seconds: float = INTERJECTION_SECONDS
    max_question_seconds: float = MAX_QUESTION_SECONDS
    count_tokens: TokenCounter = field(default=word_count, repr=False)
    name: str = "turns_v1"
    min_tokens: int = 0  # T7; 0 = off (turns_v1)

    def _pause(self) -> PauseChunker:
        return PauseChunker(
            max_tokens=self.max_tokens,
            pause_seconds=self.pause_seconds,
            hard_gap_seconds=self.hard_gap_seconds,
            overlap_segments=0,
            count_tokens=self.count_tokens,
        )

    # -- without speakers: plain pause rules, no overlap (T1) --------------------------------
    def groups(self, segments: Sequence[Segment]) -> list[tuple[int, int]]:
        return self._pause().groups(segments)

    def chunk(self, segments: Sequence[Segment]) -> list[Chunk]:
        return build_chunks(segments, self.groups(segments), self.count_tokens)

    # -- with speakers ----------------------------------------------------------------------
    def _runs(self, segments: Sequence[Segment], labels: Sequence[str | None]) -> list[_Run]:
        filled = list(labels)
        for i in range(1, len(filled)):  # T1: forward fill
            if filled[i] is None:
                filled[i] = filled[i - 1]
        first_known = next((x for x in filled if x is not None), "")
        filled = [x if x is not None else first_known for x in filled]

        runs: list[_Run] = []
        for i, sp in enumerate(filled):
            if runs and runs[-1].speaker == sp:
                runs[-1] = _Run(runs[-1].first, i, sp)
            else:
                runs.append(_Run(i, i, sp))

        merged = True  # T2: absorb interjections, until nothing changes
        while merged:
            merged = False
            for k in range(1, len(runs) - 1):
                r, prev, nxt = runs[k], runs[k - 1], runs[k + 1]
                if (
                    prev.speaker == nxt.speaker != r.speaker
                    and self._seconds(segments, r) <= self.interjection_seconds
                ):
                    runs[k - 1 : k + 2] = [_Run(prev.first, nxt.last, prev.speaker)]
                    merged = True
                    break
        return runs

    @staticmethod
    def _seconds(segments: Sequence[Segment], r: _Run) -> float:
        return segments[r.last].end - segments[r.first].start

    def chunk_with_speakers(
        self,
        segments: Sequence[Segment],
        labels: Sequence[str | None],
        host: str | None = None,
        questions: Sequence[tuple[float, float, str]] | None = None,
    ) -> list[Chunk]:
        if len(labels) != len(segments):
            raise ValueError("one label per segment")
        if not segments:
            return []
        runs = self._runs(segments, labels)
        people = [
            Run(segments[r.first].start, segments[r.last].end, r.speaker)
            for r in runs
            if r.speaker and not is_role(r.speaker)
        ]
        host = host or pick_host(people)

        # T3: units = (first, last, question): `question` is the open exchange's question run.
        # In a question + answer unit, the first chunk holds the question itself (no context).
        units: list[tuple[int, int, _Run | None, bool]] = []  # (..., starts_with_question)
        question: _Run | None = None
        asker: str | None = None  # who asked the open exchange's question
        k = 0
        while k < len(runs):
            r = runs[k]
            nxt = runs[k + 1] if k + 1 < len(runs) else None
            answered = (
                nxt is not None
                and nxt.speaker != r.speaker
                and bool(nxt.speaker)
                and not is_role(nxt.speaker)
            )
            if answered and self._is_question(segments, r, host, questions):
                question, asker = r, r.speaker
                units.append((r.first, nxt.last, r, True))  # question + its first answer run
                k += 2
                continue
            if r.speaker == (asker or host) or is_role(r.speaker):
                question, asker = None, None  # the exchange is over (T5, T6)
            units.append((r.first, r.last, question, False))
            k += 1

        pause = self._pause()
        groups: list[tuple[int, int]] = []
        contexts: list[str | None] = []
        for first, last, q, starts_with_question in units:  # T4
            for n, (a, b) in enumerate(pause.groups(segments[first : last + 1])):
                groups.append((first + a, first + b))
                needs_context = q is not None and not (starts_with_question and n == 0)
                contexts.append(
                    self._context(segments, q, q.speaker if q else host) if needs_context else None
                )

        if self.min_tokens > 0:
            groups, contexts = self._join_tiny(segments, groups, contexts)
        chunks = build_chunks(segments, groups, self.count_tokens)
        return [replace(c, context=ctx) for c, ctx in zip(chunks, contexts, strict=True)]

    def _join_tiny(
        self,
        segments: Sequence[Segment],
        groups: list[tuple[int, int]],
        contexts: list[str | None],
    ) -> tuple[list[tuple[int, int]], list[str | None]]:
        """T7: fold every chunk under min_tokens into its next (else previous) neighbour."""

        def tokens(a: int, b: int) -> int:
            return self.count_tokens(" ".join(s.text for s in segments[a : b + 1]))

        def joinable(left: tuple[int, int], right: tuple[int, int]) -> bool:
            gap = segments[right[0]].start - segments[left[1]].end
            fits = tokens(left[0], right[1]) <= self.max_tokens + self.min_tokens
            return gap < self.hard_gap_seconds and fits

        groups, contexts = list(groups), list(contexts)
        i = 0
        while i < len(groups):
            if len(groups) == 1 or tokens(*groups[i]) >= self.min_tokens:
                i += 1
                continue
            if i + 1 < len(groups) and joinable(groups[i], groups[i + 1]):
                tiny = " ".join(x.text for x in segments[groups[i][0] : groups[i][1] + 1])
                ctx = contexts[i + 1]
                if ctx is not None and tiny in ctx:
                    ctx = None  # the question it repeats is now in the chunk itself
                groups[i : i + 2] = [(groups[i][0], groups[i + 1][1])]
                contexts[i : i + 2] = [ctx]
                continue  # the joined chunk is checked again
            if i > 0 and joinable(groups[i - 1], groups[i]):
                groups[i - 1 : i + 1] = [(groups[i - 1][0], groups[i][1])]
                contexts[i - 1 : i + 1] = [contexts[i - 1]]
                continue
            i += 1  # nothing it can join: it stays
        return groups, contexts

    def _is_question(
        self,
        segments: Sequence[Segment],
        r: _Run,
        host: str | None,
        questions: Sequence[tuple[float, float, str]] | None,
    ) -> bool:
        """T3 (host rule) or T3' (the run ends with a stored question by its speaker)."""
        if questions is None:
            return (
                host is not None
                and r.speaker == host
                and self._seconds(segments, r) <= self.max_question_seconds
            )
        # matched by time, not name: stored askers can predate a renaming of the voice
        start, end = segments[r.first].start, segments[r.last].end
        return any(
            q_start < end and start - 1.5 <= q_end <= end + 1.5 for q_start, q_end, _ in questions
        )

    @staticmethod
    def _context(segments: Sequence[Segment], q: _Run, host: str | None) -> str:
        words = " ".join(s.text for s in segments[q.first : q.last + 1]).split()
        text = " ".join(words[:QUESTION_CONTEXT_WORDS]) + (
            " ..." if len(words) > QUESTION_CONTEXT_WORDS else ""
        )
        return f"Q ({host}): {text}"
