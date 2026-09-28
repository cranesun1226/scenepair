"""YouTube Data API v3 수집 클라이언트."""
from __future__ import annotations

from typing import Any

import httplib2

from googleapiclient.discovery import build


def build_client(api_key: str):
    return build("youtube", "v3", developerKey=api_key, http=httplib2.Http(timeout=15))


def _video_to_record(item: dict[str, Any]) -> dict[str, Any]:
    snippet = item.get("snippet", {})
    stats = item.get("statistics", {})
    video_id = item.get("id", "")
    if isinstance(video_id, dict):  # search.list 결과
        video_id = video_id.get("videoId", "")
    return {
        "videoId": video_id,
        "channelId": snippet.get("channelId", ""),
        "channelTitle": snippet.get("channelTitle", ""),
        "title": snippet.get("title", ""),
        "description": snippet.get("description", ""),
        "publishedAt": snippet.get("publishedAt", ""),
        "viewCount": stats.get("viewCount", ""),
        "url": f"https://www.youtube.com/watch?v={video_id}" if video_id else "",
    }


def fetch_most_popular(
    client,
    region_code: str = "KR",
    max_results: int = 50,
    max_pages: int = 1,
    category_id: str | None = None,
) -> list[dict[str, Any]]:
    """조회 시점 기준 국가별 인기 동영상(chart=mostPopular)을 가져온다."""
    records: list[dict[str, Any]] = []
    page_token: str | None = None
    for _ in range(max_pages):
        req = client.videos().list(
            part="snippet,statistics",
            chart="mostPopular",
            regionCode=region_code,
            maxResults=max_results,
            pageToken=page_token or None,
            videoCategoryId=category_id or None,
        )
        res = req.execute()
        records.extend(_video_to_record(i) for i in res.get("items", []))
        page_token = res.get("nextPageToken")
        if not page_token:
            break
    return records


def fetch_search(
    client,
    query: str,
    region_code: str = "KR",
    max_results: int = 50,
    order: str = "date",
    published_after: str | None = None,
) -> list[dict[str, Any]]:
    """키워드 검색 후 videos.list로 상세(설명란/조회수)를 채워 반환한다."""
    res = (
        client.search()
        .list(
            part="snippet",
            q=query,
            type="video",
            regionCode=region_code,
            relevanceLanguage="ko",
            order=order,
            maxResults=max_results,
            publishedAfter=published_after or None,
        )
        .execute()
    )
    ids = [
        i["id"]["videoId"]
        for i in res.get("items", [])
        if i.get("id", {}).get("videoId")
    ]
    if not ids:
        return []
    details = (
        client.videos().list(part="snippet,statistics", id=",".join(ids)).execute()
    )
    return [_video_to_record(i) for i in details.get("items", [])]


def fetch_channel_latest(
    client, channel_id: str, max_results: int = 20
) -> list[dict[str, Any]]:
    channels = client.channels().list(part="contentDetails", id=channel_id).execute()
    items = channels.get("items", [])
    if not items:
        return []
    playlist = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    res = client.playlistItems().list(part="contentDetails", playlistId=playlist, maxResults=max_results).execute()
    ids = [
        i["contentDetails"]["videoId"]
        for i in res.get("items", [])
        if i.get("contentDetails", {}).get("videoId")
    ]
    if not ids:
        return []
    details = (
        client.videos().list(part="snippet,statistics", id=",".join(ids)).execute()
    )
    return [_video_to_record(i) for i in details.get("items", [])]
