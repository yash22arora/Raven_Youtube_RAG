import pytest

from raven.ingest.chunking import PauseChunker, SemanticChunker, TimeWindowChunker
from raven.ingest.chunking.registry import CHUNKER_NAMES, make_chunker
from raven.ingest.types import word_count


@pytest.mark.parametrize(
    ("name", "cls"),
    [
        ("time_window_v1", TimeWindowChunker),
        ("pause_v1", PauseChunker),
        ("semantic_v1", SemanticChunker),
    ],
)
def test_builds_right_class(name: str, cls: type) -> None:
    chunker = make_chunker(
        name, embed=lambda texts: [[1.0] for _ in texts], count_tokens=word_count
    )
    assert isinstance(chunker, cls)
    assert chunker.name == name


def test_names_constant_matches() -> None:
    assert CHUNKER_NAMES == ("time_window_v1", "pause_v1", "semantic_v1")


def test_defaults() -> None:
    tw = make_chunker("time_window_v1")
    assert (tw.window_seconds, tw.overlap_seconds) == (60, 15)
    pause = make_chunker("pause_v1")
    assert (pause.max_tokens, pause.pause_seconds, pause.hard_gap_seconds) == (250, 1.0, 8.0)
    assert pause.overlap_segments == 1


def test_unknown_name_lists_valid_names() -> None:
    with pytest.raises(ValueError, match="time_window_v1.*pause_v1.*semantic_v1"):
        make_chunker("nope")


def test_semantic_requires_embed() -> None:
    with pytest.raises(ValueError, match="embed"):
        make_chunker("semantic_v1")
