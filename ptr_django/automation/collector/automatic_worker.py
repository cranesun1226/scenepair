"""무인 수집·재개·관계 분석·기업 캐시·결과 재전송. 서비스 DB에는 접근하지 않는다."""

import base64
import json
import os
import uuid
from datetime import timedelta

from automation.automatic_contract import MODEL, VERSION, canonical, fingerprint
from automation.collector.automatic_company import AutomaticCompanyResearch
from automation.collector.automatic_llm import LLMError, ResearchLLM
from automation.collector.research import APIError, details, execute
from automation.collector.research_http import FetchError
from automation.collector.research_store import stamp, utcnow


class AutomaticBudgetExceeded(Exception):
    pass


class AutomaticCache:
    def __init__(self, store):
        self.store = store
        self.db = store.connection
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS automatic_cache (key TEXT PRIMARY KEY, payload TEXT NOT NULL, expires TEXT NOT NULL)"
        )
        self.db.execute("DELETE FROM automatic_cache WHERE expires<=?", (stamp(),))
        self.db.commit()

    def get(self, key):
        row = self.db.execute(
            "SELECT payload FROM automatic_cache WHERE key=? AND expires>?", (key, stamp())
        ).fetchone()
        return json.loads(row[0]) if row else None

    def set(self, key, value, days=30):
        self.db.execute(
            "INSERT OR REPLACE INTO automatic_cache VALUES (?,?,?)",
            (
                key,
                json.dumps(value, ensure_ascii=False),
                (utcnow() + timedelta(days=days)).isoformat(),
            ),
        )
        self.db.commit()


def run_automatic(remote, job, store, client, budget, heartbeat):
    from automation.collector import advertiser_policy

    advertiser_policy.require_server_approval(remote)
    if os.getenv("RESEARCH_LLM_APPROVED", "false").lower() != "true":
        raise LLMError("llm_policy_not_approved")
    cache = AutomaticCache(store)
    options = job["options"]
    checkpoint = job.get("checkpoint", {})
    if checkpoint:
        try:
            run = store.get_run(checkpoint["run_id"])
        except ValueError:
            checkpoint = {}
    if not checkpoint:
        now = utcnow()
        watermark = cache.get("watermark")
        days = min(options["days"], 7) if watermark else options["days"]
        run = store.new_run(now - timedelta(days=days), now, store.directory / "exports")
        # 한 날짜 구간을 모두 읽고 다음 구간으로 이동한다. 첫 페이지를 반복하지 않는다.
        until, since = now, now - timedelta(days=days)
        while until > since:
            beginning = max(since, until - timedelta(days=1))
            store.save_job(
                run["id"],
                {
                    "key": "paid:" + beginning.isoformat(),
                    "since": beginning.isoformat(),
                    "until": until.isoformat(),
                    "done": False,
                },
            )
            until = beginning
        # 이미 발견한 영상도 갱신한다. 조회수 미달·보류·삭제·변경을 모두 재평가한다.
        retained = [row[0] for row in store.connection.execute("SELECT id FROM videos")]
        for offset in range(0, len(retained), 50):
            store.save_job(
                run["id"],
                {
                    "key": "refresh:" + str(offset),
                    "ids": retained[offset : offset + 50],
                    "done": False,
                },
            )
        heartbeat(budget.stats, {"run_id": run["id"]})
    if run.get("automatic_version", VERSION) != VERSION:
        raise LLMError("policy_changed")
    run["automatic_version"] = VERSION
    credentials = {"job_id": job["id"], "lease_token": job["lease_token"]}
    budget.stats.update(llm_calls=0, llm_search_calls=0, completed=0, held=0)
    day_key = "budget:" + utcnow().date().isoformat()
    daily = cache.get(day_key) or {"calls": 0, "searches": 0}
    max_calls = max(1, min(1000, int(os.getenv("RESEARCH_LLM_DAILY_CALLS", "100"))))
    max_search = max(1, min(1000, int(os.getenv("RESEARCH_LLM_DAILY_SEARCH_CALLS", "20"))))

    def reserve(search):
        budget.check()
        if daily["calls"] >= max_calls or search and daily["searches"] + 2 > max_search:
            raise AutomaticBudgetExceeded
        # 송신 전에 예산을 예약한다. 재시작·응답 유실도 무제한 과금하지 않는다.
        daily["calls"] += 1
        daily["searches"] += 2 if search else 0
        cache.set(day_key, daily, days=2)
        budget.stats["llm_calls"] += 1
        budget.stats["llm_search_calls"] += 2 if search else 0
        heartbeat(budget.stats, {"run_id": run["id"]})

    llm = ResearchLLM(os.getenv("RESEARCH_OPENAI_API_KEY", ""), reserve)
    researcher = AutomaticCompanyResearch(
        llm, browser=os.getenv("RESEARCH_BROWSER", "false").lower() == "true"
    )

    def transmit(page):
        outbox = page.get("outbox")
        if not outbox:
            return
        counts = remote.post("automatic-results", {**credentials, **outbox})
        for key in ("completed", "held"):
            budget.stats[key] += counts.get(key, 0)
        page.pop("outbox", None)
        page["index"] = page.get("index", 0) + 1
        store.save_job(run["id"], page)

    try:
        # refresh를 먼저 처리하여 원문 변경 시 오래된 공개 근거를 빨리 차단한다.
        for page in sorted(
            store.jobs(run["id"]), key=lambda p: not p["key"].startswith("refresh:")
        ):
            if page["done"]:
                continue
            while True:
                budget.check()
                transmit(page)
                if "records" not in page:
                    if "ids" in page:
                        ids, token = page["ids"], None
                    else:
                        params = {
                            "part": "snippet",
                            "type": "video",
                            "videoPaidProductPlacement": "true",
                            "order": "viewCount",
                            "publishedAfter": page["since"],
                            "publishedBefore": page["until"],
                            "relevanceLanguage": "ko",
                            "maxResults": 50,
                        }
                        if page.get("token"):
                            params["pageToken"] = page["token"]
                        response = execute(client.search().list(**params))
                        ids = list(
                            dict.fromkeys(
                                item["id"]["videoId"] for item in response.get("items", [])
                            )
                        )
                        token = response.get("nextPageToken")
                    page["records"] = details(client, ids, [page["key"]]) if ids else []
                    page["next_token"], page["index"] = token, 0
                    store.save_job(run["id"], page)
                while page["index"] < len(page["records"]):
                    record = page["records"][page["index"]]
                    budget.check()
                    if not record.get("available") and not page["key"].startswith("refresh:"):
                        page["index"] += 1
                        store.save_job(run["id"], page)
                        continue
                    store.save_video(record)
                    result = {
                        "version": VERSION,
                        "model": MODEL,
                        "record": record,
                        "relations": [],
                        "reason": "",
                    }
                    if not record.get("available") or record.get("paid_promotion") is not True:
                        result["reason"] = (
                            "unavailable" if not record.get("available") else "paid_marker_removed"
                        )
                    elif record["views"] < options["min_views"]:
                        result["reason"] = "below_views"
                    else:
                        try:
                            relation_key = "relations:" + fingerprint(
                                [record.get("title"), record.get("description"), MODEL, VERSION]
                            )
                            relations = cache.get(relation_key)
                            if relations is None:
                                relations = llm.relations(record)
                                cache.set(relation_key, relations)
                            if not relations:
                                result["reason"] = "advertiser_unidentified"
                            for relation in relations:
                                item = {"relation": relation}
                                result["relations"].append(item)
                                try:
                                    if relation["kind"] == "PAID":
                                        company_key = "company:" + canonical(relation["brand"])
                                        cached = cache.get(company_key)
                                        if cached is None:
                                            company, blob = researcher.investigate(
                                                relation["brand"]
                                            )
                                            cached = {
                                                "company": company,
                                                "logo_base64": base64.b64encode(blob).decode(),
                                            }
                                            # 사용 근거 없는 로고는 다음 날 보완 조사한다.
                                            cache.set(
                                                company_key,
                                                cached,
                                                days=30 if company["logo"].get("rights") else 1,
                                            )
                                        item.update(cached)
                                except (LLMError, FetchError) as exc:
                                    result["reason"] = str(exc)
                        except (LLMError, FetchError) as exc:
                            result["reason"] = str(exc)
                    page["outbox"] = {"key": str(uuid.uuid4()), "result": result}
                    store.save_job(run["id"], page)
                    transmit(page)
                    heartbeat(budget.stats, {"run_id": run["id"]})
                token = page.pop("next_token", None)
                if token:
                    if token in page.get("seen", []):
                        raise APIError("repeated_page_token")
                    page.setdefault("seen", []).append(token)
                    page["token"] = token
                    page.pop("records", None)
                else:
                    page["done"] = True
                store.save_job(run["id"], page)
                if page["done"]:
                    break
        run["complete"] = True
        store.save_run(run)
        cache.set("watermark", {"completed_at": stamp()})
        return "COMPLETE", ""
    except AutomaticBudgetExceeded:
        store.save_run(run)
        return "PARTIAL", "budget_exhausted"
