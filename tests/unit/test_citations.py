import pytest

from raven.citations import format_timestamp, youtube_timestamp_url


def test_url_opens_video_at_the_given_second():
    assert youtube_timestamp_url("abc123", 522) == "https://www.youtube.com/watch?v=abc123&t=522s"


def test_url_floors_fractional_seconds():
    # Caption segments start at fractional seconds; never round *past* the start of the quote.
    assert youtube_timestamp_url("abc123", 522.9).endswith("&t=522s")


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(0, "00:00"), (59.9, "00:59"), (522, "08:42"), (3600, "1:00:00"), (3723, "1:02:03")],
)
def test_format_timestamp_matches_youtube_style(seconds, expected):
    assert format_timestamp(seconds) == expected


@pytest.mark.parametrize("fn", [lambda s: youtube_timestamp_url("x", s), format_timestamp])
def test_negative_seconds_are_rejected(fn):
    with pytest.raises(ValueError):
        fn(-1)
