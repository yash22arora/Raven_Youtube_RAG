"""Audio of a video through yt-dlp, for speaker diarization.

The audio is only used to find out WHO speaks when (raven.speakers); the YouTube captions stay
the text. So it is kept small: MP3 at 48 kbps, 16 kHz, mono (pyannote works on 16 kHz mono
anyway; YouTube's audio is already lossy, so a lossless copy gains nothing). About 22 MB per hour,
one file per video at `<out_dir>/<video_id>.mp3`. Older downloads may be `.flac`; they still count.

Needs ffmpeg installed (`brew install ffmpeg`). Recent yt-dlp may also need a JavaScript runtime
to read YouTube (`brew install deno`).

Like transcripts, this talks to YouTube, so it sits behind an interface (`AudioSource`) and the
tests use fakes. A bot check or rate limit is reported as `TranscriptBlocked`, the same "stop
the whole run" signal the transcript fetch uses; any other error is `AudioFetchError` (this
video only).

Rules (the tests check each one):

    A1. A file already at `<out_dir>/<video_id>.mp3` or `.flac` is returned as it is; yt-dlp is
        not called.
    A2. Otherwise download the best audio and convert it to 48 kbps, 16 kHz, mono MP3.
"""

from pathlib import Path
from typing import Any, Protocol

from raven.youtube.transcripts import TranscriptBlocked

AUDIO_EXTENSIONS = ("mp3", "flac")  # new downloads are mp3; flac from before Dec 2026 still counts
MP3_KBPS = "48"


def find_audio(out_dir: Path, video_id: str) -> Path | None:
    """The audio file already downloaded for `video_id`, if any (A1)."""
    for ext in AUDIO_EXTENSIONS:
        path = out_dir / f"{video_id}.{ext}"
        if path.exists():
            return path
    return None


class AudioFetchError(Exception):
    """Getting the audio of THIS video failed (not a block). Leave it to be retried."""


class AudioSource(Protocol):
    def download(self, video_id: str, out_dir: Path) -> Path: ...


_YT_DLP_ERRORS = ("DownloadError", "ExtractorError")
_BLOCK_HINTS = ("not a bot", "confirm you", "429", "Too Many Requests")


class YtDlpAudioSource:
    """Adapter over `yt-dlp` + ffmpeg: audio only, 48 kbps 16 kHz mono MP3."""

    def __init__(self, ydl_class: Any | None = None) -> None:
        self._ydl_class = ydl_class

    def _get_ydl_class(self) -> Any:
        if self._ydl_class is None:
            from yt_dlp import YoutubeDL

            self._ydl_class = YoutubeDL
        return self._ydl_class

    def download(self, video_id: str, out_dir: Path) -> Path:
        existing = find_audio(out_dir, video_id)
        if existing is not None:  # A1
            return existing
        target = out_dir / f"{video_id}.mp3"
        out_dir.mkdir(parents=True, exist_ok=True)
        options = {
            "format": "bestaudio/best",
            "outtmpl": str(out_dir / f"{video_id}.%(ext)s"),
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": MP3_KBPS,  # >= 10 means a bitrate in kbps
                }
            ],
            "postprocessor_args": {"extractaudio": ["-ar", "16000", "-ac", "1"]},
            "allowed_extractors": ["youtube"],  # only YouTube's extractor is loaded (L5 hardening)
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
        }
        try:
            with self._get_ydl_class()(options) as ydl:
                ydl.download([f"https://www.youtube.com/watch?v={video_id}"])
        except Exception as exc:
            raise _map_error(exc) from exc
        if not target.exists():
            raise AudioFetchError(f"{video_id}: yt-dlp finished but {target} was not created")
        return target


def _map_error(exc: Exception) -> Exception:
    """Bot checks and rate limits mean blocked; everything else is a per-video failure.

    Matched by class name along the MRO, like chapters._map_error, so we do not import
    yt-dlp's exception classes.
    """
    names = {cls.__name__ for cls in type(exc).__mro__}
    message = str(exc)
    if names & set(_YT_DLP_ERRORS) and any(hint in message for hint in _BLOCK_HINTS):
        return TranscriptBlocked(message)
    return AudioFetchError(message)
