import pytest
from tests.unit.ingest.helpers import back_to_back

from raven.ingest.types import Segment, build_chunks, load_segments, word_count


def test_build_chunks_takes_timestamps_from_boundary_segments():
    segs = [Segment("a b", 10.0, 2.0), Segment("c", 12.5, 1.5), Segment("d e f", 14.0, 3.0)]
    chunks = build_chunks(segs, [(0, 1), (1, 2)])

    assert [c.index for c in chunks] == [0, 1]
    assert (chunks[0].start_seconds, chunks[0].end_seconds) == (10.0, 14.0)
    assert (chunks[1].start_seconds, chunks[1].end_seconds) == (12.5, 17.0)
    assert chunks[1].text == "c d e f"
    assert chunks[1].token_count == 4
    assert (chunks[1].first_segment, chunks[1].last_segment) == (1, 2)


@pytest.mark.parametrize("group", [(2, 1), (-1, 0), (0, 3)])
def test_build_chunks_rejects_impossible_groups(group):
    with pytest.raises(ValueError):
        build_chunks(back_to_back(["a", "b", "c"]), [group])


def test_word_count():
    assert word_count("  nvidia ka   valuation ") == 3


def test_fixture_loads(fixtures_dir):
    segs = load_segments(fixtures_dir / "transcripts" / "synthetic_hinglish_nvda.json")
    assert segs[0].text == "[Music]"
    assert segs[1].start == 3.2
