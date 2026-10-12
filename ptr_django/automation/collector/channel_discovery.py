"""매일 검색 한도 안에서 채널 후보만 발굴하고 서버 DB에 접수한다."""

import re
from datetime import datetime, timedelta

from automation.collector.automatic_discovery import failed_page, ready
from automation.collector.research import APIError, execute
from automation.collector.research_store import utcnow

QUERIES = (
    "브이로그",
    "먹방",
    "요리",
    "뷰티",
    "패션",
    "게임",
    "여행",
    "운동",
    "건강",
    "육아",
    "일상",
    "반려동물",
    "자동차",
    "테크",
    "리뷰",
    "경제",
    "교육",
    "음악",
    "캠핑",
    "취미",
)


def search_channels(store, run, client, budget, remote, job, cache):
    now = utcnow()
    state = cache.get("channel-search-state:v1") or {"turn": 0, "pages": {}}
    turn = state["turn"] % len(QUERIES)
    key = "channel-search:" + str(turn)
    page = store.job(run["id"], key) or {"key": key, "done": False}
    if not ready(page):
        return page.get("retry_reason", "")
    cursor = state["pages"].get(str(turn), {})
    if cursor.get("completed_at") and datetime.fromisoformat(
        cursor["completed_at"]
    ) > now - timedelta(days=1):
        state["turn"] += 1
        cache.set("channel-search-state:v1", state, days=30)
        return ""
    if cursor.get("fetched_at") and datetime.fromisoformat(cursor["fetched_at"]) <= now - timedelta(
        days=30
    ):
        cursor = {}
    try:
        if "channels" not in page:
            params = {
                "part": "snippet",
                "type": "channel",
                "q": QUERIES[turn],
                "relevanceLanguage": "ko",
                "regionCode": "KR",
                "maxResults": 50,
                "order": "relevance",
            }
            if cursor.get("token"):
                params["pageToken"] = cursor["token"]
            result = execute(client.search().list(**params))
            channels = {}
            for item in result.get("items", []):
                channel = item.get("id", {}).get("channelId")
                if isinstance(channel, str) and re.fullmatch(r"UC[A-Za-z0-9_-]{22}", channel):
                    korean = bool(
                        re.search(r"[가-힣]", (item.get("snippet") or {}).get("title", ""))
                    )
                    channels[channel] = {
                        "channel_id": channel,
                        "language_hint": "ko" if korean else "unknown",
                    }
            page.update(
                channels=list(channels.values()),
                next_token=result.get("nextPageToken"),
                fetched_at=now.isoformat(),
            )
            store.save_job(run["id"], page)
        remote.post(
            "discovered-channels",
            {"job_id": job["id"], "lease_token": job["lease_token"], "channels": page["channels"]},
        )
        cache.set("channel-intake-wait", {}, days=0)
        budget.stats["channel_search_results"] = budget.stats.get(
            "channel_search_results", 0
        ) + len(page["channels"])
        state["pages"][str(turn)] = {
            "token": page.get("next_token"),
            "fetched_at": page["fetched_at"],
        }
        if not page.get("next_token"):
            state["pages"][str(turn)]["completed_at"] = now.isoformat()
        state["turn"] += 1
        cache.set("channel-search-state:v1", state, days=30)
        page = {"key": key, "done": False}
        store.save_job(run["id"], page)
        budget.stats["discovery_steps"] = budget.stats.get("discovery_steps", 0) + 1
        return ""
    except APIError as exc:
        return failed_page(page, exc, store, run, cache)
