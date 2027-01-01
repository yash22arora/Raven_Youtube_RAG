"""Thin client for the YouTube Data API v3 (API-key auth, read-only).

We use it for exactly three things: turn a handle into a channel, list a channel's uploads, and
look up video durations. Transcripts do NOT come from here (the official API only gives captions
to the video's owner), see `raven.youtube.transcripts`.

Quota (default 10,000 units/day): every call used here costs 1 unit, so ingesting ~10 channels
is far below the limit. Listing uploads via the uploads playlist is used instead of `search`
(100 units per call).
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

BASE_URL = "https://www.googleapis.com/youtube/v3"
QUOTA_REASONS = ("quotaExceeded", "dailyLimitExceeded")
SKIPPED_TITLES = ("Private video", "Deleted video")
_DURATION = re.compile(r"^P(?:(?P<d>\d+)D)?(?:T(?:(?P<h>\d+)H)?(?:(?P<m>\d+)M)?(?:(?P<s>\d+)S)?)?$")


class YouTubeApiError(Exception):
    def __init__(self, status: int, reason: str, message: str) -> None:
        super().__init__(f"YouTube API error {status} ({reason}): {message}")
        self.status = status
        self.reason = reason
        self.message = message


class QuotaExceeded(YouTubeApiError):
    """Daily quota used up. Nothing to do but wait until it resets (midnight Pacific)."""


class ChannelNotFound(Exception):
    pass


@dataclass(frozen=True)
class ChannelInfo:
    youtube_channel_id: str
    name: str
    uploads_playlist_id: str


@dataclass(frozen=True)
class VideoInfo:
    youtube_video_id: str
    title: str
    description: str
    published_at: datetime  # timezone-aware, UTC


@dataclass(frozen=True)
class VideoDetails:
    """One video's metadata, for deciding whether it can be added (raven.worker's check)."""

    youtube_video_id: str
    youtube_channel_id: str
    channel_title: str
    title: str
    description: str
    published_at: datetime
    duration_seconds: int
    privacy: str  # public | unlisted | private
    live: str  # none | live | upcoming
    audio_language: str | None  # snippet.defaultAudioLanguage, often missing


def parse_iso8601_duration(value: str) -> int:
    """'PT1H2M3S' -> 3723. YouTube durations use the ISO 8601 form; livestreams give 'P0D'."""
    match = _DURATION.match(value)
    if not match:
        raise ValueError(f"not an ISO 8601 duration: {value!r}")
    parts = {k: int(v) if v else 0 for k, v in match.groupdict().items()}
    return parts["d"] * 86400 + parts["h"] * 3600 + parts["m"] * 60 + parts["s"]


def parse_published_at(value: str) -> datetime:
    """'2026-12-01T10:00:00Z' -> aware UTC datetime."""
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def _normalize_handle(handle: str) -> str:
    return handle if handle.startswith("@") else f"@{handle}"


class YouTubeDataClient:
    def __init__(self, api_key: str, http: httpx.Client | None = None) -> None:
        self._api_key = api_key
        self._http = http or httpx.Client(timeout=30)

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        """One GET with the key attached; maps API error bodies to our exceptions."""
        response = self._http.get(f"{BASE_URL}/{path}", params={**params, "key": self._api_key})
        if response.is_success:
            return response.json()
        error = _error_body(response)
        reason, message = error["reason"], error["message"]
        cls = QuotaExceeded if reason in QUOTA_REASONS else YouTubeApiError
        raise cls(response.status_code, reason, message)

    def resolve_channel(self, handle_or_id: str) -> ChannelInfo:
        """Accepts '@handle', 'handle' or a 'UC...' channel id."""
        key = handle_or_id.strip()
        params: dict[str, Any] = {"part": "snippet,contentDetails"}
        if key.startswith("UC") and not key.startswith("@"):
            params["id"] = key
        else:
            params["forHandle"] = _normalize_handle(key)
        items = self._get("channels", params).get("items", [])
        if not items:
            raise ChannelNotFound(f"no channel found for {handle_or_id!r}")
        item = items[0]
        return ChannelInfo(
            youtube_channel_id=item["id"],
            name=item["snippet"]["title"],
            uploads_playlist_id=item["contentDetails"]["relatedPlaylists"]["uploads"],
        )

    def iter_upload_pages(
        self,
        uploads_playlist_id: str,
        published_after: datetime | None = None,
    ) -> Iterator[list[VideoInfo]]:
        """Yield the uploads playlist one page (up to 50 videos) at a time, newest first.

        A generator, so the next page is only requested when the caller asks for it: discovery
        can stop as soon as it has enough long videos. Stops at the first video older than
        `published_after` (the playlist is newest-first, so every later one is older too).
        """
        page_token: str | None = None
        while True:
            params: dict[str, Any] = {
                "part": "snippet,contentDetails",
                "playlistId": uploads_playlist_id,
                "maxResults": 50,
            }
            if page_token:
                params["pageToken"] = page_token
            data = self._get("playlistItems", params)
            page: list[VideoInfo] = []
            for item in data.get("items", []):
                video = _video_from_item(item)
                if video is None:
                    continue
                if published_after and video.published_at < published_after:
                    if page:
                        yield page
                    return
                page.append(video)
            if page:
                yield page
            page_token = data.get("nextPageToken")
            if not page_token:
                return

    def list_uploads(
        self,
        uploads_playlist_id: str,
        max_videos: int = 50,
        published_after: datetime | None = None,
    ) -> list[VideoInfo]:
        """Newest-first uploads, at most `max_videos`, stopping at the `published_after` cutoff."""
        videos: list[VideoInfo] = []
        for page in self.iter_upload_pages(uploads_playlist_id, published_after):
            videos.extend(page[: max_videos - len(videos)])
            if len(videos) >= max_videos:
                break
        return videos

    def video_details(self, video_id: str) -> VideoDetails | None:
        """Metadata of one video (1 quota unit); None if it doesn't exist or is private."""
        data = self._get("videos", {"part": "snippet,contentDetails,status", "id": video_id})
        items = data.get("items", [])
        if not items:
            return None
        item = items[0]
        snippet, details, status = item["snippet"], item["contentDetails"], item.get("status", {})
        return VideoDetails(
            youtube_video_id=item["id"],
            youtube_channel_id=snippet["channelId"],
            channel_title=snippet.get("channelTitle", ""),
            title=snippet.get("title", ""),
            description=snippet.get("description", ""),
            published_at=parse_published_at(snippet["publishedAt"]),
            duration_seconds=parse_iso8601_duration(details.get("duration", "P0D")),
            privacy=status.get("privacyStatus", "public"),
            live=snippet.get("liveBroadcastContent", "none"),
            audio_language=snippet.get("defaultAudioLanguage"),
        )

    def video_durations(self, video_ids: list[str]) -> dict[str, int]:
        """Seconds per video id. The API accepts at most 50 ids per request."""
        durations: dict[str, int] = {}
        for i in range(0, len(video_ids), 50):
            batch = video_ids[i : i + 50]
            data = self._get("videos", {"part": "contentDetails", "id": ",".join(batch)})
            for item in data.get("items", []):
                durations[item["id"]] = parse_iso8601_duration(item["contentDetails"]["duration"])
        return durations


def _error_body(response: httpx.Response) -> dict[str, str]:
    try:
        error = response.json()["error"]
        reason = (error.get("errors") or [{}])[0].get("reason", "unknown")
        return {"reason": reason, "message": error.get("message", "")}
    except (ValueError, KeyError, TypeError):
        return {"reason": "unknown", "message": response.text[:200]}


def _video_from_item(item: dict[str, Any]) -> VideoInfo | None:
    """Playlist item -> VideoInfo, or None for private/deleted entries.

    `videoPublishedAt` is when the VIDEO went public; `snippet.publishedAt` is when it was added
    to the playlist (usually the same for uploads). Private/deleted entries are recognisable by
    their placeholder title.
    """
    snippet = item.get("snippet", {})
    details = item.get("contentDetails", {})
    published = details.get("videoPublishedAt") or snippet.get("publishedAt")
    if snippet.get("title") in SKIPPED_TITLES or not published:
        return None
    return VideoInfo(
        youtube_video_id=details.get("videoId") or snippet["resourceId"]["videoId"],
        title=snippet.get("title", ""),
        description=snippet.get("description", ""),
        published_at=parse_published_at(published),
    )
