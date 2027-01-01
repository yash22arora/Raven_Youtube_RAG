"""YouTube Data API client, tested against hand-written responses (no network)."""

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from raven.youtube.data_api import (
    ChannelNotFound,
    QuotaExceeded,
    YouTubeApiError,
    YouTubeDataClient,
    parse_iso8601_duration,
)

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "youtube"


def load(name: str) -> dict:
    return json.loads((FIX / name).read_text())


def make_client(handler) -> tuple[YouTubeDataClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    http = httpx.Client(transport=httpx.MockTransport(wrapped))
    return YouTubeDataClient("KEY", http=http), seen


@pytest.mark.parametrize(
    ("value", "seconds"),
    [("PT1H2M3S", 3723), ("PT45S", 45), ("P0D", 0), ("P1DT2H", 93600), ("PT10M", 600)],
)
def test_parse_duration(value: str, seconds: int) -> None:
    assert parse_iso8601_duration(value) == seconds


def test_parse_duration_rejects_garbage() -> None:
    with pytest.raises(ValueError):
        parse_iso8601_duration("12 minutes")


@pytest.mark.parametrize("handle", ["@examplefinance", "examplefinance"])
def test_resolve_by_handle(handle: str) -> None:
    client, seen = make_client(lambda r: httpx.Response(200, json=load("channel_by_handle.json")))
    info = client.resolve_channel(handle)
    assert seen[0].url.params["forHandle"] == "@examplefinance"
    assert seen[0].url.params["key"] == "KEY"
    assert seen[0].url.params["part"] == "snippet,contentDetails"
    assert info.youtube_channel_id == "UCabc123exampleChannel01"
    assert info.name == "Example Finance"
    assert info.uploads_playlist_id == "UUabc123exampleChannel01"


def test_resolve_by_channel_id() -> None:
    client, seen = make_client(lambda r: httpx.Response(200, json=load("channel_by_handle.json")))
    client.resolve_channel("UCabc123exampleChannel01")
    assert seen[0].url.params["id"] == "UCabc123exampleChannel01"
    assert "forHandle" not in seen[0].url.params


def test_resolve_unknown_channel() -> None:
    client, _ = make_client(lambda r: httpx.Response(200, json=load("channel_empty.json")))
    with pytest.raises(ChannelNotFound):
        client.resolve_channel("@nobody")


def playlist_handler(request: httpx.Request) -> httpx.Response:
    page = "playlist_page2.json" if request.url.params.get("pageToken") == "PAGE2" else None
    return httpx.Response(200, json=load(page or "playlist_page1.json"))


def test_list_uploads_paginates_and_skips_private() -> None:
    client, seen = make_client(playlist_handler)
    videos = client.list_uploads("UU1", max_videos=50)
    assert [v.youtube_video_id for v in videos] == [
        "vidAAA00001",
        "vidBBB00002",
        "vidCCC00003",
        "vidDDD00004",
    ]
    assert len(seen) == 2
    assert seen[1].url.params["pageToken"] == "PAGE2"
    # videoPublishedAt wins over the playlist's own publishedAt, and the datetime is aware UTC
    assert videos[0].published_at == datetime(2026, 12, 5, 8, 30, tzinfo=UTC)


def test_iter_upload_pages_fetches_one_page_at_a_time() -> None:
    client, seen = make_client(playlist_handler)
    pages = client.iter_upload_pages("UU1")
    first = next(pages)
    assert len(seen) == 1  # the second page is only requested when someone asks for it
    rest = [video for page in pages for video in page]
    assert len(seen) == 2
    assert [v.youtube_video_id for v in first + rest] == [
        "vidAAA00001",
        "vidBBB00002",
        "vidCCC00003",
        "vidDDD00004",
    ]


def test_list_uploads_respects_max_videos() -> None:
    client, seen = make_client(playlist_handler)
    videos = client.list_uploads("UU1", max_videos=2)
    assert len(videos) == 2
    assert len(seen) == 1  # no second page needed


def test_list_uploads_stops_at_published_after() -> None:
    client, _ = make_client(playlist_handler)
    cutoff = datetime(2026, 11, 1, tzinfo=UTC)
    videos = client.list_uploads("UU1", published_after=cutoff)
    assert [v.youtube_video_id for v in videos] == ["vidAAA00001", "vidBBB00002", "vidCCC00003"]


def test_video_durations_batches_of_50() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        ids = request.url.params["id"].split(",")
        items = [{"id": i, "contentDetails": {"duration": "PT1M"}} for i in ids]
        return httpx.Response(200, json={"items": items})

    client, seen = make_client(handler)
    ids = [f"v{i}" for i in range(120)]
    durations = client.video_durations(ids)
    assert len(seen) == 3
    assert [len(r.url.params["id"].split(",")) for r in seen] == [50, 50, 20]
    assert len(durations) == 120
    assert set(durations.values()) == {60}


def test_video_durations_parses_fixture() -> None:
    client, _ = make_client(lambda r: httpx.Response(200, json=load("videos_durations.json")))
    assert client.video_durations(["vidAAA00001", "vidBBB00002"]) == {
        "vidAAA00001": 725,
        "vidBBB00002": 45,
    }


def test_quota_error_maps_to_quota_exceeded() -> None:
    client, _ = make_client(lambda r: httpx.Response(403, json=load("error_quota.json")))
    with pytest.raises(QuotaExceeded) as info:
        client.resolve_channel("@x")
    assert info.value.status == 403
    assert info.value.reason == "quotaExceeded"


def test_other_error_is_generic_api_error() -> None:
    client, _ = make_client(lambda r: httpx.Response(400, json=load("error_bad_key.json")))
    with pytest.raises(YouTubeApiError) as info:
        client.resolve_channel("@x")
    assert not isinstance(info.value, QuotaExceeded)
    assert info.value.status == 400


def test_video_details_reads_metadata_for_the_worker_check() -> None:
    item = {
        "id": "5WOTYJKKits",
        "snippet": {
            "channelId": "UCabc",
            "channelTitle": "Stitch'd",
            "title": "Do You Need Marriage to Be Happy?",
            "description": "chapters...",
            "publishedAt": "2026-12-01T10:00:00Z",
            "liveBroadcastContent": "none",
            "defaultAudioLanguage": "en-IN",
        },
        "contentDetails": {"duration": "PT34M12S"},
        "status": {"privacyStatus": "public"},
    }
    client, seen = make_client(lambda r: httpx.Response(200, json={"items": [item]}))
    d = client.video_details("5WOTYJKKits")
    assert d is not None and d.youtube_channel_id == "UCabc" and d.duration_seconds == 2052
    assert (d.privacy, d.live, d.audio_language) == ("public", "none", "en-IN")
    assert d.published_at == datetime(2026, 12, 1, 10, tzinfo=UTC)
    assert seen[0].url.params["id"] == "5WOTYJKKits"
    assert seen[0].url.params["part"] == "snippet,contentDetails,status"
    empty, _ = make_client(lambda r: httpx.Response(200, json={"items": []}))
    assert empty.video_details("aaaaaaaaaaa") is None
