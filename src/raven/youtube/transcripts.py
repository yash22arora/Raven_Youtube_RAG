"""Transcript source behind an interface, plus the language-choice rule.

Why an interface: YouTube blocks datacenter IPs and changes its internals often. Everything else
(pipeline, tests) only knows `TranscriptSource.fetch(video_id)`, so the scraping library can be
swapped for a paid transcript API without touching the rest.

Two failure kinds matter and are kept apart:
  TranscriptUnavailable  THIS video has no usable transcript. Mark it and move on.
  TranscriptBlocked      YouTube is refusing US (IP block, rate limit, PO token). Every further
                         request will fail too, so the caller must stop the whole run.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from raven.ingest.types import Segment

PREFERRED_LANGUAGES = ("en", "en-IN", "en-GB", "en-US")
FALLBACK_LANGUAGES = ("hi",)


class TranscriptUnavailable(Exception):
    """No captions, captions disabled, or the video is private/removed/age-restricted."""


class TranscriptBlocked(Exception):
    """YouTube is refusing our requests. Stop the run; retry later or from another network."""


@dataclass(frozen=True)
class FetchedTranscript:
    language: str
    is_generated: bool
    segments: list[Segment]


@dataclass(frozen=True)
class TranscriptMeta:
    language_code: str
    is_generated: bool


class TranscriptSource(Protocol):
    def fetch(self, video_id: str) -> FetchedTranscript: ...


def choose_transcript(
    available: Sequence[TranscriptMeta],
    preferred: Sequence[str] = PREFERRED_LANGUAGES,
    fallback: Sequence[str] = FALLBACK_LANGUAGES,
) -> TranscriptMeta | None:
    """Pick one transcript: manual EN, auto EN, manual HI, auto HI, else None.

    Hinglish decision (provisional): when a video has no English captions we keep the Hindi
    auto-captions as they are, untranslated. They are in Devanagari script, which keyword search
    won't match against Latin-script queries; whether to translate or transliterate is decided
    with real samples and the chunking benchmark (see docs/PLAN.md, open questions).
    Within a language group, the order of `preferred` / `fallback` breaks ties.
    """
    for languages in (preferred, fallback):
        for generated in (False, True):
            for code in languages:
                for meta in available:
                    if meta.language_code == code and meta.is_generated == generated:
                        return meta
    return None


class YouTubeTranscriptApiSource:
    """Adapter over the `youtube-transcript-api` package (v1.2.x)."""

    def __init__(self, api: Any | None = None, proxy_config: Any | None = None) -> None:
        self._api = api
        self._proxy_config = proxy_config

    def _get_api(self) -> Any:
        if self._api is None:
            from youtube_transcript_api import YouTubeTranscriptApi

            self._api = YouTubeTranscriptApi(proxy_config=self._proxy_config)
        return self._api

    def fetch(self, video_id: str) -> FetchedTranscript:
        try:
            transcripts = list(self._get_api().list(video_id))
            metas = [TranscriptMeta(t.language_code, t.is_generated) for t in transcripts]
            chosen = choose_transcript(metas)
            if chosen is None:
                raise TranscriptUnavailable(f"{video_id}: no English or Hindi captions")
            fetched = transcripts[metas.index(chosen)].fetch()
        except (TranscriptUnavailable, TranscriptBlocked):
            raise
        except Exception as exc:
            raise _map_error(exc) from exc
        segments = [Segment(s.text, float(s.start), float(s.duration)) for s in fetched]
        return FetchedTranscript(chosen.language_code, chosen.is_generated, segments)


_BLOCKED_ERRORS = ("RequestBlocked", "IpBlocked", "PoTokenRequired")
_UNAVAILABLE_ERRORS = (
    "TranscriptsDisabled",
    "NoTranscriptFound",
    "VideoUnavailable",
    "VideoUnplayable",
    "AgeRestricted",
    "InvalidVideoId",
)


def _map_error(exc: Exception) -> Exception:
    """Translate the library's exceptions into ours; unknown ones pass through unchanged.

    Matched by class name along the MRO (IpBlocked is a subclass of RequestBlocked) so we do not
    depend on the library's import paths, which moved between versions. A plain HTTP 429 from
    the library's own request wrapper also means "slow down / blocked".
    """
    names = {cls.__name__ for cls in type(exc).__mro__}
    if names & set(_BLOCKED_ERRORS):
        return TranscriptBlocked(str(exc))
    if "YouTubeRequestFailed" in names and "429" in str(exc):
        return TranscriptBlocked(str(exc))
    if names & set(_UNAVAILABLE_ERRORS):
        return TranscriptUnavailable(str(exc))
    return exc
