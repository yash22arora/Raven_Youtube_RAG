"""YouTube's own chapters through yt-dlp. Rules are in raven/youtube/chapters.py.

No network: yt-dlp's `YoutubeDL` is replaced by a fake that returns a canned info dict or
raises the error yt-dlp would raise.
"""

import pytest

from raven.ingest.chapters import Chapter
from raven.youtube.chapters import (
    ChapterFetchError,
    YtDlpChapterSource,
    chapters_from_info,
)
from raven.youtube.transcripts import TranscriptBlocked


def info(*chapters):
    return {
        "id": "abc",
        "chapters": [{"start_time": s, "end_time": e, "title": t} for s, e, t in chapters],
    }


# ---------------------------------------------------------------- chapters_from_info (Y1-Y5)


def test_auto_chapters_become_chapters():
    got = chapters_from_info(
        info(
            (0.0, 131.0, "The promise and peril of AI"),
            (131.0, 553.0, "Defining AI"),
            (553.0, 834.0, "Regulation"),
        ),
        900,
    )
    assert got == [
        Chapter(0, 131, "The promise and peril of AI"),
        Chapter(131, 553, "Defining AI"),
        Chapter(553, 900, "Regulation"),  # Y3: the last one runs to the video's end
    ]


def test_no_chapters_key_or_none():
    assert chapters_from_info({"id": "abc"}, 600) == []
    assert chapters_from_info({"id": "abc", "chapters": None}, 600) == []


def test_ends_come_from_the_next_start_not_from_yt_dlp():
    # Y3: yt-dlp's end_time can overlap or leave gaps; the next chapter's start is the truth
    got = chapters_from_info(info((0, 70, "A"), (60, 200, "B"), (200, 250, "C")), 300)
    assert [(c.start, c.end) for c in got] == [(0, 60), (60, 200), (200, 300)]


def test_unordered_untitled_and_out_of_range_entries():
    got = chapters_from_info(
        info((120, 0, "C"), (0, 0, "  A  "), (60, 0, ""), (60, 0, "B"), (900, 0, "after the end")),
        300,
    )
    # Y1 sorted by start, Y2 empty titles and starts at/after the end dropped, Y4 titles trimmed
    assert got == [Chapter(0, 60, "A"), Chapter(60, 120, "B"), Chapter(120, 300, "C")]


def test_duplicate_start_keeps_the_first():
    got = chapters_from_info(
        info((0, 0, "A"), (60, 0, "B"), (60, 0, "B again"), (120, 0, "C")), 300
    )
    assert [c.title for c in got] == ["A", "B", "C"]


def test_too_few_chapters_is_no_chapters():
    assert chapters_from_info(info((0, 60, "A"), (60, 120, "B")), 300) == []  # Y5


# ---------------------------------------------------------------- YtDlpChapterSource


class FakeYDL:
    """Stands in for yt_dlp.YoutubeDL: a context manager with extract_info."""

    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    def __call__(self, options):
        self.options = options
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download=True):
        self.calls.append((url, download))
        if self.error:
            raise self.error
        return self.result


class DownloadError(Exception):  # same class name as yt_dlp.utils.DownloadError
    pass


def test_fetch_asks_for_metadata_only():
    ydl = FakeYDL(info((0, 0, "A"), (60, 0, "B"), (120, 0, "C")))
    got = YtDlpChapterSource(ydl_class=ydl).fetch("abc", 300)
    assert [c.title for c in got] == ["A", "B", "C"]
    assert ydl.calls == [("https://www.youtube.com/watch?v=abc", False)]
    assert ydl.options["skip_download"] is True


@pytest.mark.parametrize(
    "message",
    [
        "ERROR: [youtube] abc: Sign in to confirm you’re not a bot. Use --cookies-from-browser",
        "ERROR: Unable to download webpage: HTTP Error 429: Too Many Requests",
    ],
)
def test_bot_check_and_rate_limit_mean_blocked(message):
    source = YtDlpChapterSource(ydl_class=FakeYDL(error=DownloadError(message)))
    with pytest.raises(TranscriptBlocked):
        source.fetch("abc", 300)


def test_other_errors_are_a_fetch_error():
    source = YtDlpChapterSource(ydl_class=FakeYDL(error=DownloadError("ERROR: Video unavailable")))
    with pytest.raises(ChapterFetchError):
        source.fetch("abc", 300)
