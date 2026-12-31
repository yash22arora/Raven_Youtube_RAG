"""Which links become a job: only YouTube video ids, nothing else reaches the worker."""

import pytest

from raven.jobs import BadLink, UnsafeJob, assert_video_id, parse_video_id

ID = "5WOTYJKKits"


@pytest.mark.parametrize(
    "link",
    [
        ID,
        f"https://www.youtube.com/watch?v={ID}",
        f"https://youtube.com/watch?v={ID}&t=81s",
        f"http://m.youtube.com/watch?feature=share&v={ID}",
        f"www.youtube.com/watch?v={ID}",
        f"https://youtu.be/{ID}?si=abc",
        f"https://www.youtube.com/embed/{ID}",
        f"https://www.youtube.com/live/{ID}?feature=share",
        f"  https://music.youtube.com/watch?v={ID}  ",
    ],
)
def test_youtube_links_give_the_video_id(link):
    assert parse_video_id(link) == ID


@pytest.mark.parametrize(
    "link",
    [
        "",
        "hello",
        "https://evil.example.com/watch?v=5WOTYJKKits",
        "https://youtube.com.evil.example/watch?v=5WOTYJKKits",
        "https://www.youtube.com/watch?v=../../etc/pa",
        "https://www.youtube.com/watch?v=5WOTYJKKits;rm",
        "https://www.youtube.com/@NikhilKamath",
        "https://www.youtube.com/playlist?list=PL123",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "https://youtu.be/",
        "5WOTYJKKit",
        "$(touch x)abc",
    ],
)
def test_everything_else_is_refused(link):
    with pytest.raises(BadLink):
        parse_video_id(link)


def test_shorts_are_refused_with_a_reason():
    with pytest.raises(BadLink, match="Shorts"):
        parse_video_id(f"https://www.youtube.com/shorts/{ID}")


@pytest.mark.parametrize("bad", ["../../../x", "5WOTYJKKits\n", "a b c d e f", None, 42, ""])
def test_the_worker_refuses_a_bad_id_even_from_the_database(bad):
    with pytest.raises(UnsafeJob):
        assert_video_id(bad)
    assert assert_video_id(ID) == ID
