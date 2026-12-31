from raven.retrieval.dedupe import dedupe_hits, find_teasers, shingles, teaser_share
from raven.retrieval.types import Hit

TEASER = "credit is not an urban phenomenon in india six out of the ten loans go to rural places"
FULL = (
    "so let us begin with the story. " + TEASER.replace("ten", "10") + " and that is the "
    "picture we see everywhere today in the country"
)


def chunk(cid, start, end, text):
    return Hit(chunk_id=cid, video_id="v", start=start, end=end, text=text)


def corpus():
    return [
        chunk(
            1, 0, 20, "Credit is not an urban phenomenon in India. Six out of the 10 loans go to "
        ),
        chunk(
            2, 20, 60, "welcome to the show today we talk about many different things in finance"
        ),
        chunk(3, 60, 120, FULL),
        chunk(4, 120, 180, "a completely different topic about gold and silver prices over time"),
    ]


def test_shingles_normalise_case_and_punctuation():
    assert shingles("Hello, World! A b c d e f g h", n=3) == shingles(
        "hello world a b c d e f g h", 3
    )
    assert shingles("only three words", n=8) == set()


def test_teaser_is_found_with_its_original():
    found = find_teasers(corpus(), threshold=0.5, n=4)
    assert found == {1: (3,)}


def test_non_recurring_chunks_are_not_flagged():
    chunks = corpus()
    found = find_teasers(chunks, threshold=0.5, n=4)
    assert 2 not in found and 3 not in found and 4 not in found
    assert teaser_share(chunks[3], chunks, n=4) == 0.0


def test_a_later_original_is_not_a_teaser_of_the_earlier_one():
    # chunk 3 contains chunk 1's words, but chunk 1 is earlier: only 1 can be the teaser
    assert 3 not in find_teasers(corpus(), threshold=0.1, n=4)


def test_dedupe_drops_teaser_when_original_is_present():
    chunks = corpus()
    teasers = find_teasers(chunks, threshold=0.5, n=4)
    hits = [chunk(1, 0, 20, "t"), chunk(3, 60, 120, "o"), chunk(4, 120, 180, "x")]
    out = dedupe_hits(hits, teasers, {c.chunk_id: c for c in chunks})
    assert [h.chunk_id for h in out] == [3, 4]
    assert [h.rank for h in out] == [1, 2]


def test_dedupe_replaces_teaser_when_original_missing():
    chunks = corpus()
    teasers = find_teasers(chunks, threshold=0.5, n=4)
    hits = [Hit(1, "v", 0, 20, score=0.9, rank=1), chunk(4, 120, 180, "x")]
    out = dedupe_hits(hits, teasers, {c.chunk_id: c for c in chunks})
    assert [h.chunk_id for h in out] == [3, 4]
    assert out[0].score == 0.9 and out[0].start == 60


def test_dedupe_keeps_teaser_when_original_unknown_and_no_duplicates_appear():
    out = dedupe_hits([chunk(1, 0, 20, "t")], {1: (99,)}, {})
    assert [h.chunk_id for h in out] == [1]
    # two teasers pointing at the same original give one hit
    teasers = {1: (3,), 2: (3,)}
    origin = {3: chunk(3, 60, 120, "o")}
    out = dedupe_hits([chunk(1, 0, 20, "a"), chunk(2, 20, 60, "b")], teasers, origin)
    assert [h.chunk_id for h in out] == [3]
