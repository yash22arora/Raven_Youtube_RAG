"""Rules EVERY chunker must follow, whatever its strategy.

If one of these fails, the chunker would break citations (wrong timestamps), lose content
(some of the transcript is never searchable) or produce duplicate/out-of-order chunks.
"""

import pytest
from tests.unit.ingest.helpers import hashing_embedder, long_transcript

from raven.ingest.chunking import PauseChunker, SemanticChunker, TimeWindowChunker
from raven.ingest.types import load_segments


def _chunkers():
    return [
        TimeWindowChunker(window_seconds=60, overlap_seconds=15),
        PauseChunker(max_tokens=60, pause_seconds=1.0, hard_gap_seconds=8.0, overlap_segments=1),
        SemanticChunker(embed=hashing_embedder(), buffer=1, max_tokens=60),
    ]


CHUNKER_IDS = ["time_window", "pause", "semantic"]


@pytest.fixture(params=["fixture_file", "long"])
def segments(request, fixtures_dir):
    if request.param == "fixture_file":
        return load_segments(fixtures_dir / "transcripts" / "synthetic_hinglish_nvda.json")
    return long_transcript()


@pytest.mark.parametrize("chunker", _chunkers(), ids=CHUNKER_IDS)
class TestEveryChunker:
    def test_empty_input_gives_no_chunks(self, chunker):
        assert chunker.chunk([]) == []

    def test_single_segment_gives_one_chunk(self, chunker, segments):
        chunks = chunker.chunk(segments[:1])
        assert [(c.first_segment, c.last_segment) for c in chunks] == [(0, 0)]

    def test_every_segment_is_in_at_least_one_chunk(self, chunker, segments):
        covered = set()
        for c in chunker.chunk(segments):
            covered.update(range(c.first_segment, c.last_segment + 1))
        assert covered == set(range(len(segments)))

    def test_timestamps_come_from_the_segments(self, chunker, segments):
        for c in chunker.chunk(segments):
            assert c.start_seconds == segments[c.first_segment].start
            assert c.end_seconds == segments[c.last_segment].end
            assert c.text == " ".join(
                s.text for s in segments[c.first_segment : c.last_segment + 1]
            )

    def test_chunks_move_forward_and_each_adds_something_new(self, chunker, segments):
        chunks = chunker.chunk(segments)
        assert [c.index for c in chunks] == list(range(len(chunks)))
        for prev, nxt in zip(chunks, chunks[1:], strict=False):
            assert nxt.first_segment > prev.first_segment
            assert nxt.last_segment > prev.last_segment

    def test_is_deterministic(self, chunker, segments):
        assert chunker.chunk(segments) == chunker.chunk(segments)
