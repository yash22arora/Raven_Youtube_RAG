"""YouTube's own chapters, read through yt-dlp, for videos whose description has none.

Many videos show chapters on YouTube that are NOT in the description: YouTube makes them
automatically. They are only on the watch page, so yt-dlp reads that page (one request per video,
no download) and returns them as `info["chapters"]`, a list of {start_time, end_time, title}.
The description list (raven.ingest.chapters) always wins; this is the fallback.

Like transcripts, this talks to YouTube, so it sits behind an interface (`ChapterSource`) and
the tests use fakes. A bot check or rate limit is reported as `TranscriptBlocked`, the same
"stop the whole run" signal the transcript fetch uses.

Rules (the tests check each one):

    Y1. Take info["chapters"] (missing or None means none) and sort it by start_time.
    Y2. Drop entries with an empty or whitespace title, a missing start_time, or a start_time
        at or after the video's duration. When two entries share a start, keep the first
        (the sort is stable).
    Y3. Each chapter ends where the next one starts; the last ends at the video's duration.
        yt-dlp's own end_time is ignored, so the chapters never overlap or leave gaps.
    Y4. Titles are stripped.
    Y5. Fewer than MIN_CHAPTERS chapters left means no chapters at all: return [].
"""

from typing import Any, Protocol

from raven.ingest.chapters import MIN_CHAPTERS, Chapter
from raven.youtube.transcripts import TranscriptBlocked


class ChapterFetchError(Exception):
    """Reading chapters for THIS video failed (not a block). Leave it to be retried."""


class ChapterSource(Protocol):
    def fetch(self, video_id: str, duration_seconds: float) -> list[Chapter]: ...


def chapters_from_info(info: dict, duration_seconds: float) -> list[Chapter]:
    """Chapters from a yt-dlp info dict (Y1-Y5); [] when YouTube shows none."""
    entries = sorted(info.get("chapters") or [], key=lambda e: e.get("start_time") or 0.0)  # Y1
    starts: list[tuple[float, str]] = []
    for entry in entries:
        start = entry.get("start_time")
        title = (entry.get("title") or "").strip()  # Y4
        if not title or start is None or start >= duration_seconds:  # Y2
            continue
        if starts and starts[-1][0] == start:  # Y2: same start, keep the first
            continue
        starts.append((float(start), title))
    if len(starts) < MIN_CHAPTERS:  # Y5
        return []
    ends = [s for s, _ in starts[1:]] + [float(duration_seconds)]  # Y3
    return [Chapter(s, e, t) for (s, t), e in zip(starts, ends, strict=True)]


_YT_DLP_ERRORS = ("DownloadError", "ExtractorError")
_BLOCK_HINTS = ("not a bot", "confirm you", "429", "Too Many Requests")


class YtDlpChapterSource:
    """Adapter over `yt-dlp`: reads the watch page only, never downloads the video."""

    def __init__(self, ydl_class: Any | None = None) -> None:
        self._ydl_class = ydl_class

    def _get_ydl_class(self) -> Any:
        if self._ydl_class is None:
            from yt_dlp import YoutubeDL

            self._ydl_class = YoutubeDL
        return self._ydl_class

    def fetch(self, video_id: str, duration_seconds: float) -> list[Chapter]:
        options = {
            "skip_download": True,
            "allowed_extractors": ["youtube"],  # only YouTube's extractor is loaded (L5 hardening)
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "ignore_no_formats_error": True,
        }
        try:
            with self._get_ydl_class()(options) as ydl:
                info = ydl.extract_info(
                    f"https://www.youtube.com/watch?v={video_id}", download=False
                )
        except Exception as exc:
            raise _map_error(exc) from exc
        return chapters_from_info(info or {}, duration_seconds)


def _map_error(exc: Exception) -> Exception:
    """Bot checks and rate limits mean blocked; everything else is a per-video failure.

    Matched by class name along the MRO, like transcripts._map_error, so we do not import
    yt-dlp's exception classes.
    """
    names = {cls.__name__ for cls in type(exc).__mro__}
    message = str(exc)
    if names & set(_YT_DLP_ERRORS) and any(hint in message for hint in _BLOCK_HINTS):
        return TranscriptBlocked(message)
    return ChapterFetchError(message)
