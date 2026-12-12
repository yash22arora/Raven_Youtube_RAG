"""SemanticChunker. Algorithm in raven/ingest/chunking/semantic.py.

`topic_embedder` gives exact one-hot vectors per topic, so distances are exactly 0 within a
topic and exactly 1 across topics: the expected breakpoints can be worked out by hand.
"""

import pytest
from tests.unit.ingest.helpers import back_to_back, hashing_embedder, topic_embedder

from raven.ingest.chunking import PauseChunker, SemanticChunker

NVDA = [
    "nvidia data center revenue",
    "gpu demand from hyperscalers",
    "nvidia margins are strong",
    "blackwell gpu ramp",
    "nvidia valuation looks stretched",
    "gpu supply is improving",
]
GOLD = [
    "gold ki baat karte hain",
    "gold is a good hedge",
    "central banks buying gold",
    "hedge against rupee weakness",
    "gold etf flows",
    "sovereign gold bonds",
]
TOPICS = {"nvda": ["nvidia", "gpu", "blackwell"], "gold": ["gold", "hedge"]}


def test_context_texts_include_neighbours():
    segs = back_to_back(["a", "b", "c", "d"])
    chunker = SemanticChunker(embed=hashing_embedder(), buffer=1)
    assert chunker.context_texts(segs) == ["a b", "a b c", "b c d", "c d"]
    chunker0 = SemanticChunker(embed=hashing_embedder(), buffer=0)
    assert chunker0.context_texts(segs) == ["a", "b", "c", "d"]


def test_distances_are_one_minus_cosine():
    chunker = SemanticChunker(embed=hashing_embedder())
    got = chunker.distances([[1, 0], [1, 0], [0, 1], [0, -1]])
    assert got == pytest.approx([0.0, 1.0, 2.0])
    assert chunker.distances([[3, 4], [6, 8]]) == pytest.approx([0.0])  # length doesn't matter


def test_splits_on_a_topic_change_even_without_a_pause():
    segs = back_to_back(NVDA + GOLD)  # continuous speech, no gap at the switch
    chunker = SemanticChunker(embed=topic_embedder(TOPICS), buffer=0, max_tokens=1000)
    assert chunker.groups(segs) == [(0, 5), (6, 11)]
    # ...which the pause chunker cannot see:
    assert PauseChunker(max_tokens=1000).groups(segs) == [(0, 11)]


def test_embeds_the_whole_video_in_one_call():
    embed = topic_embedder(TOPICS)
    SemanticChunker(embed=embed, buffer=1, max_tokens=1000).groups(back_to_back(NVDA + GOLD))
    assert len(embed.calls) == 1
    assert len(embed.calls[0]) == 12


def test_single_segment_needs_no_embedding():
    embed = hashing_embedder()
    groups = SemanticChunker(embed=embed).groups(back_to_back(["only one line"]))
    assert groups == [(0, 0)]
    assert embed.calls == []


def test_no_breaks_when_every_distance_is_equal():
    segs = back_to_back(NVDA)  # one topic: every distance is exactly 0
    chunker = SemanticChunker(embed=topic_embedder(TOPICS), buffer=0, max_tokens=1000)
    assert chunker.groups(segs) == [(0, 5)]


def test_oversized_groups_are_split_to_fit_max_tokens():
    segs = back_to_back([f"nvidia w{i}" for i in range(12)])  # one topic, 2 words each
    chunker = SemanticChunker(embed=topic_embedder(TOPICS), buffer=0, max_tokens=5)
    assert chunker.groups(segs) == [(0, 1), (2, 3), (4, 5), (6, 7), (8, 9), (10, 11)]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"buffer": -1},
        {"breakpoint_percentile": 0},
        {"breakpoint_percentile": 100},
        {"max_tokens": 0},
    ],
)
def test_invalid_settings_are_rejected(kwargs):
    with pytest.raises(ValueError):
        SemanticChunker(embed=hashing_embedder(), **kwargs)
