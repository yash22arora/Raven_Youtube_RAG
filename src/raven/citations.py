"""Turning a (video, second) pair into something a human can click."""


def youtube_timestamp_url(video_id: str, seconds: float) -> str:
    """Link that opens the video at `seconds` (floored to a whole second)."""
    if seconds < 0:
        raise ValueError("seconds must be >= 0")
    return f"https://www.youtube.com/watch?v={video_id}&t={int(seconds)}s"


def format_timestamp(seconds: float) -> str:
    """522 -> '08:42', 3723 -> '1:02:03' (the format YouTube shows)."""
    if seconds < 0:
        raise ValueError("seconds must be >= 0")
    total = int(seconds)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"
