"""Audio through yt-dlp. Rules are in raven/youtube/audio.py. No network, no ffmpeg."""

from pathlib import Path

import pytest

from raven.youtube.audio import AudioFetchError, YtDlpAudioSource
from raven.youtube.transcripts import TranscriptBlocked


class FakeYDL:
    """Stands in for yt_dlp.YoutubeDL; `download` writes the file ffmpeg would produce."""

    def __init__(self, error=None, write=True):
        self.error, self.write, self.urls = error, write, []

    def __call__(self, options):
        self.options = options
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def download(self, urls):
        self.urls.extend(urls)
        if self.error:
            raise self.error
        if self.write:
            out = Path(self.options["outtmpl"].replace("%(ext)s", "mp3"))
            out.write_bytes(b"fLaC")


class DownloadError(Exception):  # same class name as yt_dlp.utils.DownloadError
    pass


def test_download_asks_for_48kbps_16khz_mono_mp3(tmp_path):
    ydl = FakeYDL()
    got = YtDlpAudioSource(ydl_class=ydl).download("abc", tmp_path / "audio")

    assert got == tmp_path / "audio" / "abc.mp3"
    assert got.exists()
    assert ydl.urls == ["https://www.youtube.com/watch?v=abc"]
    opts = ydl.options
    assert opts["format"] == "bestaudio/best"
    assert opts["postprocessors"] == [
        {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "48"}
    ]
    assert opts["postprocessor_args"] == {"extractaudio": ["-ar", "16000", "-ac", "1"]}
    assert opts["outtmpl"] == str(tmp_path / "audio" / "abc.%(ext)s")
    assert opts["quiet"] is True
    assert opts["noplaylist"] is True


@pytest.mark.parametrize("ext", ["mp3", "flac"])  # flac: downloads from before the switch
def test_existing_file_short_circuits(tmp_path, ext):
    (tmp_path / f"abc.{ext}").write_bytes(b"audio")
    ydl = FakeYDL()

    got = YtDlpAudioSource(ydl_class=ydl).download("abc", tmp_path)

    assert got == tmp_path / f"abc.{ext}"
    assert ydl.urls == []


@pytest.mark.parametrize(
    "message",
    [
        "ERROR: [youtube] abc: Sign in to confirm you’re not a bot. Use --cookies-from-browser",
        "ERROR: Unable to download webpage: HTTP Error 429: Too Many Requests",
    ],
)
def test_bot_check_and_rate_limit_mean_blocked(tmp_path, message):
    source = YtDlpAudioSource(ydl_class=FakeYDL(error=DownloadError(message)))
    with pytest.raises(TranscriptBlocked):
        source.download("abc", tmp_path)


def test_other_errors_are_an_audio_fetch_error(tmp_path):
    source = YtDlpAudioSource(ydl_class=FakeYDL(error=DownloadError("ERROR: Video unavailable")))
    with pytest.raises(AudioFetchError):
        source.download("abc", tmp_path)


def test_missing_output_file_is_an_audio_fetch_error(tmp_path):
    with pytest.raises(AudioFetchError):
        YtDlpAudioSource(ydl_class=FakeYDL(write=False)).download("abc", tmp_path)
