import pytest

from raven.ingest.chunking import PauseChunker, SemanticChunker, TimeWindowChunker
from raven.ingest.chunking.registry import CHUNKER_NAMES, make_chunker
from raven.ingest.chunking.turns import TurnsChunker
from raven.ingest.types import word_count


@pytest.mark.parametrize(
    ("name", "cls"),
    [
        ("time_window_v1", TimeWindowChunker),
        ("pause_v1", PauseChunker),
        ("semantic_v1", SemanticChunker),
        ("semantic_v2", SemanticChunker),
        ("turns_v1", TurnsChunker),
        ("turns_v2", TurnsChunker),
    ],
)
def test_builds_right_class(name: str, cls: type) -> None:
    chunker = make_chunker(
        name, embed=lambda texts: [[1.0] for _ in texts], count_tokens=word_count
    )
    assert isinstance(chunker, cls)
    assert chunker.name == name


def test_names_constant_matches() -> None:
    assert CHUNKER_NAMES == (
        "time_window_v1",
        "pause_v1",
        "semantic_v1",
        "semantic_v2",
        "turns_v1",
        "turns_v2",
    )


def test_turns_v2_is_turns_v1_plus_tiny_chunk_joining() -> None:
    v1, v2 = make_chunker("turns_v1"), make_chunker("turns_v2")
    assert (v1.min_tokens, v2.min_tokens) == (0, 40)
    assert (v1.max_tokens, v1.pause_seconds) == (v2.max_tokens, v2.pause_seconds)


def test_defaults() -> None:
    tw = make_chunker("time_window_v1")
    assert (tw.window_seconds, tw.overlap_seconds) == (60, 15)
    pause = make_chunker("pause_v1")
    assert (pause.max_tokens, pause.pause_seconds, pause.hard_gap_seconds) == (250, 1.0, 8.0)
    assert pause.overlap_segments == 1
    turns = make_chunker("turns_v1", count_tokens=word_count)
    assert (turns.max_tokens, turns.pause_seconds, turns.hard_gap_seconds) == (250, 1.0, 8.0)
    assert turns.count_tokens is word_count
    embed = lambda texts: [[1.0] for _ in texts]  # noqa: E731
    assert make_chunker("semantic_v1", embed=embed).breakpoint_percentile == 90
    # v2 cuts only at the top 5% of meaning jumps: fewer, larger chunks than v1
    v2 = make_chunker("semantic_v2", embed=embed)
    assert (v2.breakpoint_percentile, v2.buffer, v2.max_tokens) == (95, 1, 300)


def test_unknown_name_lists_valid_names() -> None:
    with pytest.raises(ValueError, match="time_window_v1.*pause_v1.*semantic_v1"):
        make_chunker("nope")


@pytest.mark.parametrize("name", ["semantic_v1", "semantic_v2"])
def test_semantic_requires_embed(name: str) -> None:
    with pytest.raises(ValueError, match="embed"):
        make_chunker(name)
