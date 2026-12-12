"""Language choice + the youtube-transcript-api adapter (with a fake api, no network)."""

import pytest

from raven.ingest.types import Segment
from raven.youtube.transcripts import (
    TranscriptBlocked,
    TranscriptMeta,
    TranscriptUnavailable,
    YouTubeTranscriptApiSource,
    choose_transcript,
)


def M(code: str, generated: bool) -> TranscriptMeta:
    return TranscriptMeta(code, generated)


def test_nothing_available() -> None:
    assert choose_transcript([]) is None


def test_unsupported_languages_only() -> None:
    assert choose_transcript([M("fr", False), M("de", True)]) is None


def test_manual_english_beats_everything() -> None:
    avail = [M("hi", False), M("en", True), M("en", False)]
    assert choose_transcript(avail) == M("en", False)


def test_auto_english_beats_manual_hindi() -> None:
    assert choose_transcript([M("hi", False), M("en", True)]) == M("en", True)


def test_manual_hindi_beats_auto_hindi() -> None:
    assert choose_transcript([M("hi", True), M("hi", False)]) == M("hi", False)


def test_auto_hindi_is_last_resort() -> None:
    assert choose_transcript([M("fr", False), M("hi", True)]) == M("hi", True)


def test_preferred_order_among_english_variants() -> None:
    avail = [M("en-US", False), M("en-GB", False), M("en-IN", False)]
    assert choose_transcript(avail) == M("en-IN", False)


def test_manual_variant_beats_auto_plain_english() -> None:
    assert choose_transcript([M("en", True), M("en-GB", False)]) == M("en-GB", False)


def test_custom_language_lists() -> None:
    avail = [M("en", False), M("ta", False)]
    assert choose_transcript(avail, preferred=("ta",), fallback=("en",)) == M("ta", False)


# --- adapter -------------------------------------------------------------------------------


class Snippet:
    def __init__(self, text: str, start: float, duration: float) -> None:
        self.text, self.start, self.duration = text, start, duration


class FakeTranscript:
    def __init__(self, code: str, generated: bool, snippets: list[Snippet]) -> None:
        self.language_code, self.is_generated, self._snippets = code, generated, snippets

    def fetch(self) -> list[Snippet]:
        return self._snippets


class FakeApi:
    def __init__(self, transcripts: list[FakeTranscript] | None = None, error=None) -> None:
        self._transcripts, self._error = transcripts or [], error

    def list(self, video_id: str) -> list[FakeTranscript]:
        if self._error:
            raise self._error
        return self._transcripts


# The library's real exception classes need constructor args; classes with the same names and
# MRO are enough for the name-based mapping and keep the test independent of its internals.
class CouldNotRetrieveTranscript(Exception):
    pass


class RequestBlocked(CouldNotRetrieveTranscript):
    pass


class IpBlocked(RequestBlocked):
    pass


class PoTokenRequired(CouldNotRetrieveTranscript):
    pass


class TranscriptsDisabled(CouldNotRetrieveTranscript):
    pass


class AgeRestricted(CouldNotRetrieveTranscript):
    pass


class YouTubeRequestFailed(CouldNotRetrieveTranscript):
    pass


def test_adapter_picks_and_converts() -> None:
    api = FakeApi(
        [
            FakeTranscript("hi", True, [Snippet("namaste", 0, 1)]),
            FakeTranscript("en", True, [Snippet("hello", 1.5, 2.0), Snippet("world", 3.5, 1.0)]),
        ]
    )
    result = YouTubeTranscriptApiSource(api=api).fetch("vid")
    assert result.language == "en"
    assert result.is_generated is True
    assert result.segments == [Segment("hello", 1.5, 2.0), Segment("world", 3.5, 1.0)]


def test_adapter_no_usable_language_is_unavailable() -> None:
    api = FakeApi([FakeTranscript("fr", False, [])])
    with pytest.raises(TranscriptUnavailable):
        YouTubeTranscriptApiSource(api=api).fetch("vid")


@pytest.mark.parametrize("error", [TranscriptsDisabled(), AgeRestricted()])
def test_adapter_maps_unavailable(error: Exception) -> None:
    with pytest.raises(TranscriptUnavailable):
        YouTubeTranscriptApiSource(api=FakeApi(error=error)).fetch("vid")


@pytest.mark.parametrize(
    "error",
    [RequestBlocked(), IpBlocked(), PoTokenRequired(), YouTubeRequestFailed("429 Too Many")],
)
def test_adapter_maps_blocked(error: Exception) -> None:
    with pytest.raises(TranscriptBlocked):
        YouTubeTranscriptApiSource(api=FakeApi(error=error)).fetch("vid")


def test_adapter_other_http_failure_passes_through() -> None:
    with pytest.raises(YouTubeRequestFailed):
        YouTubeTranscriptApiSource(api=FakeApi(error=YouTubeRequestFailed("500 oops"))).fetch("v")


def test_adapter_unknown_error_passes_through() -> None:
    with pytest.raises(KeyError):
        YouTubeTranscriptApiSource(api=FakeApi(error=KeyError("boom"))).fetch("vid")
