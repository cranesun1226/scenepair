"""새 표본 검증 계획과 고정 표본 선택. 기본 동작은 외부 API를 호출하지 않는다."""

import argparse
import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

from automation.automatic_contract import MODEL, fingerprint, korean_video
from automation.collector.research import APIError, details, execute
from automation.collector.research_store import stamp, utcnow
from automation.collector.server_worker import LimitedClient
from automation.collector.youtube_client import build_client


class SampleBudget:
    def __init__(self, heartbeat, max_api=200, max_search=80, max_videos=1000, seconds=1800):
        self.heartbeat = heartbeat
        self.max_api, self.max_search, self.max_videos = max_api, max_search, max_videos
        self.deadline = time.monotonic() + seconds
        self.stats = {"api_calls": 0, "search_calls": 0, "videos": 0}
        self.ids = set()

    def check(self):
        self.heartbeat(self.stats)
        if time.monotonic() >= self.deadline:
            raise APIError("budget_exhausted")

    def before(self, resource, parameters):
        self.check()
        ids = (
            set(parameters.get("id", "").split(",")) - {""}
            if resource == "videos" and "snippet" in parameters.get("part", "")
            else set()
        )
        if (
            self.stats["api_calls"] >= self.max_api
            or resource == "search"
            and self.stats["search_calls"] >= self.max_search
            or len(self.ids | ids) > self.max_videos
        ):
            raise APIError("budget_exhausted")
        self.stats["api_calls"] += 1
        if resource == "search":
            self.stats["search_calls"] += 1
        self.ids |= ids
        self.stats["videos"] = len(self.ids)


def save(path, value):
    path = Path(path)
    repository = Path(__file__).resolve().parents[3]
    if repository == Path(repository.anchor):
        repository = Path(__file__).resolve().parents[2]
    if path.resolve().is_relative_to(repository):
        raise ValueError("artifact_inside_repository")
    if path.exists():
        raise ValueError("artifact_exists")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as file:
        json.dump(value, file, ensure_ascii=False, indent=2)


def make_plan(excluded, now=None):
    now = now or utcnow()
    return {
        "version": 1,
        "model": MODEL,
        "target": 100,
        "language": "ko",
        "min_views": 10000,
        "since": (now - timedelta(days=7)).isoformat(),
        "until": now.isoformat(),
        "order": "date",
        "exclude_ids": sorted(set(excluded)),
        "max_pages": 20,
        "max_api_calls": 100,
        "publish": False,
    }


def select(plan, client):
    if plan["version"] != 1 or plan["target"] != 100 or plan["publish"] is not False:
        raise ValueError("invalid_plan")
    selected, seen, token = [], set(plan["exclude_ids"]), None
    for _ in range(min(20, plan["max_pages"])):
        params = {
            "part": "snippet",
            "type": "video",
            "videoPaidProductPlacement": "true",
            "order": "date",
            "publishedAfter": plan["since"],
            "publishedBefore": plan["until"],
            "relevanceLanguage": "ko",
            "maxResults": 50,
        }
        if token:
            params["pageToken"] = token
        response = execute(client.search().list(**params))
        ids = []
        for item in response.get("items", []):
            vid = item["id"]["videoId"]
            if vid not in seen:
                ids.append(vid)
                seen.add(vid)
        for record in details(client, ids, ["validation-unseen"]) if ids else []:
            if (
                record.get("available")
                and record.get("paid_promotion") is True
                and record.get("views", 0) >= plan["min_views"]
                and korean_video(record)
            ):
                selected.append(record)
                if len(selected) == 100:
                    return {
                        "plan_fingerprint": fingerprint(plan),
                        "selected_at": stamp(),
                        "expires_at": (
                            min(datetime.fromisoformat(r["fetched_at"]) for r in selected)
                            + timedelta(days=30)
                        ).isoformat(),
                        "records": selected,
                    }
        token = response.get("nextPageToken")
        if not token:
            break
    raise ValueError("insufficient_unseen_sample")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "select"))
    parser.add_argument("--plan", required=True)
    parser.add_argument("--exclude", help="기존 video_id의 JSON 배열")
    parser.add_argument("--output")
    parser.add_argument("--execute", action="store_true", help="select의 실제 API 호출 명시")
    args = parser.parse_args()
    try:
        if args.mode == "plan":
            if not args.exclude or args.execute:
                raise ValueError("exclude_required")
            excluded = json.loads(Path(args.exclude).read_text())
            if not isinstance(excluded, list) or any(not isinstance(x, str) for x in excluded):
                raise ValueError("invalid_exclusions")
            save(args.plan, make_plan(excluded))
            print(json.dumps({"status": "ready", "api_calls": 0, "target": 100}))
        else:
            if not args.execute or not args.output:
                raise ValueError("execute_and_output_required")
            if Path(args.output).exists():
                raise ValueError("artifact_exists")
            plan = json.loads(Path(args.plan).read_text())
            if datetime.fromisoformat(plan["until"]) <= utcnow() - timedelta(days=30):
                raise ValueError("plan_expired")
            budget = SampleBudget(
                lambda stats: None,
                max_api=min(100, plan["max_api_calls"]),
                max_search=20,
                max_videos=1000,
            )
            key = os.environ.get("YOUTUBE_API_KEY", "")
            if not key:
                raise ValueError("youtube_not_configured")
            result = select(plan, LimitedClient(build_client(key), budget))
            save(args.output, result)
            print(json.dumps({"status": "selected", "videos": 100, "stats": budget.stats}))
    except (ValueError, APIError) as exc:
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    main()
