"""무인 수집·재개·관계 분석·기업 캐시·결과 재전송. 서비스 DB에는 접근하지 않는다."""

import base64
import json
import os
import re
import uuid
from datetime import datetime, timedelta

from automation.automatic_contract import (
    MODEL,
    VERSION,
    canonical,
    fingerprint,
    korean_video,
    relationship_attributes,
)
from automation.collector.automatic_company import AutomaticCompanyResearch
from automation.collector.automatic_llm import LLMError, ResearchLLM, grounded_relation
from automation.collector.relationship_fallback import refine_relationships
from automation.collector.relationship_sources import company_link_leads, supplement
from automation.collector.research import APIError, details, execute
from automation.collector.research_http import FetchError
from automation.collector.research_store import stamp, utcnow
from automation.collector.transcript_source import (
    CachedTranscript,
    fetch_free_transcript,
    fetch_transcript,
)

CACHE_VERSION = 17
RELATION_VERSION = 7
COMPANY_VERSION = 4


def brand_keywords(llm):
    """방금 판정한 영상의 브랜드별 키워드. 형식이 다르면 비운다."""
    value = getattr(llm, "last_keywords", None)
    return dict(value) if isinstance(value, dict) else {}


def relation_retention_days(record):
    """재개된 페이지도 실제 API 수집 시각부터 30일만 원문을 보관한다."""
    try:
        fetched = datetime.fromisoformat(record["fetched_at"])
        return max(0, min(30, (fetched + timedelta(days=30) - utcnow()).total_seconds() / 86400))
    except (KeyError, TypeError, ValueError):
        return 0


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

    if os.getenv("RESEARCH_LLM_APPROVED", "false").lower() != "true":
        raise LLMError("llm_policy_not_approved")
    cache = AutomaticCache(store)
    options = job["options"]
    if options.get("target_language", "ko") not in {"ko", "all"}:
        raise LLMError("invalid_language")
    checkpoint = job.get("checkpoint", {})
    if checkpoint:
        try:
            run = store.get_run(checkpoint["run_id"])
        except ValueError:
            checkpoint = {}
    if not checkpoint:
        now = utcnow()
        watermark = cache.get("watermark")
        since = now - timedelta(days=options["days"])
        if watermark and watermark.get("covered_until"):
            # 완료 시각 대신 실제 검색한 상한부터 재개하고 경계를 하루 겹친다.
            covered = datetime.fromisoformat(watermark["covered_until"])
            since = min(now, covered) - timedelta(days=1)
        run = store.new_run(since, now, store.directory / "exports")
        # 한 날짜 구간을 모두 읽고 다음 구간으로 이동한다. 첫 페이지를 반복하지 않는다.
        until = now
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
        if options.get("refresh_feed_version") == 1:
            cursor, seen, cursors = "", set(retained), set()
            while True:
                budget.check()
                page = remote.post(
                    "refresh-videos",
                    {"job_id": job["id"], "lease_token": job["lease_token"], "cursor": cursor},
                )
                ids, next_cursor = page.get("video_ids"), page.get("next_cursor")
                if not isinstance(ids, list) or len(ids) > 50 or not isinstance(next_cursor, str):
                    raise LLMError("invalid_refresh_feed")
                if any(
                    not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", v) for v in ids
                ):
                    raise LLMError("invalid_refresh_feed")
                for video_id in ids:
                    if video_id not in seen:
                        seen.add(video_id)
                        retained.append(video_id)
                if not next_cursor:
                    break
                if not ids or next_cursor != ids[-1] or next_cursor in cursors:
                    raise LLMError("invalid_refresh_feed")
                cursors.add(next_cursor)
                cursor = next_cursor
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
    run["algorithm_version"] = CACHE_VERSION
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

    transcript_limit = max(0, min(1000, int(os.getenv("RESEARCH_TRANSCRIPT_DAILY_CALLS", "30"))))

    def reserve_transcript():
        budget.check()
        if daily.get("transcripts", 0) >= transcript_limit:
            raise AutomaticBudgetExceeded
        daily["transcripts"] = daily.get("transcripts", 0) + 1
        cache.set(day_key, daily, days=2)
        budget.stats["transcript_calls"] = budget.stats.get("transcript_calls", 0) + 1
        heartbeat(budget.stats, {"run_id": run["id"]})

    llm = ResearchLLM(os.getenv("RESEARCH_OPENAI_API_KEY", ""), reserve)
    researcher = AutomaticCompanyResearch(
        llm, browser=os.getenv("RESEARCH_BROWSER", "false").lower() == "true"
    )

    def transmit(page):
        outbox = page.get("outbox")
        if not outbox:
            return
        if page.get("outbox_algorithm") != CACHE_VERSION:
            # 이전 알고리즘의 결과는 새 서버에 반복 전송하지 않고 같은 원문을 재평가한다.
            page.pop("outbox", None)
            page.pop("outbox_algorithm", None)
            store.save_job(run["id"], page)
            return
        budget.check()
        counts = remote.post("automatic-results", {**credentials, **outbox})
        for key in ("completed", "held"):
            budget.stats[key] += counts.get(key, 0)
        page.pop("outbox", None)
        page.pop("outbox_algorithm", None)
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
                    elif options.get("target_language", "ko") == "ko" and not korean_video(record):
                        result["reason"] = "outside_language"
                    elif record["views"] < options["min_views"]:
                        result["reason"] = "below_views"
                    else:
                        try:
                            relation_key = "relations:" + fingerprint(
                                [
                                    record.get("video_id"),
                                    record.get("channel_id"),
                                    record.get("title"),
                                    record.get("description"),
                                    MODEL,
                                    VERSION,
                                    RELATION_VERSION,
                                    os.getenv("RESEARCH_BROWSER", "false").lower() == "true",
                                ]
                            )
                            supplemental_queried = False
                            cached_relations = cache.get(relation_key)
                            relations = None
                            # 브랜드별 홍보 대상 키워드. 관계 판정과 같은 호출에서 받아 함께 캐시한다.
                            keywords = {}
                            if isinstance(cached_relations, dict):
                                relations = cached_relations["relations"]
                                cached_keywords = cached_relations.get("keywords")
                                if isinstance(cached_keywords, dict):
                                    keywords = dict(cached_keywords)
                                record["supplemental_sources"] = cached_relations.get(
                                    "supplemental_sources", []
                                )
                                record["link_candidates"] = cached_relations.get(
                                    "link_candidates", []
                                )
                                result.update(cached_relations.get("diagnostics", {}))
                                if record["supplemental_sources"]:
                                    current, errors = supplement(record, client)
                                    supplemental_queried = True

                                    def stable(sources):
                                        return [
                                            {k: v for k, v in source.items() if k != "checked_at"}
                                            for source in sources
                                        ]

                                    if stable(current) != stable(record["supplemental_sources"]):
                                        relations = None
                                    record["supplemental_sources"] = current
                                    result["supplemental_diagnostics"] = {
                                        "browser": record.get("browser_diagnostics"),
                                        "sources": len(current),
                                        "errors": errors,
                                    }
                            if relations is None:
                                relations = llm.relations(record)
                                keywords = brand_keywords(llm)
                                result["initial_relations"] = relations
                                candidates = (
                                    list(getattr(llm, "last_candidates", []))
                                    if isinstance(getattr(llm, "last_candidates", []), list)
                                    else []
                                )
                                if (
                                    not any(r["kind"] == "PAID" for r in relations)
                                    and not supplemental_queried
                                ):
                                    sources, errors = supplement(record, client)
                                    result["supplemental_diagnostics"] = {
                                        "browser": record.get("browser_diagnostics"),
                                        "sources": len(sources),
                                        "errors": errors,
                                    }
                                    if sources:
                                        record["supplemental_sources"] = sources
                                        previous = relations
                                        relations = llm.relations(record)
                                        keywords = {**keywords, **brand_keywords(llm)}
                                        names = {canonical(r["brand"]) for r in relations}
                                        relations = (
                                            relations
                                            + [
                                                r
                                                for r in previous
                                                if canonical(r["brand"]) not in names
                                            ]
                                        )[:10]
                                result["candidate_count"] = len(
                                    {canonical(r["brand"]) for r in relations}
                                )
                                result["initial_candidate_count"] = len(candidates)
                                result["relationship_version"] = RELATION_VERSION
                            relations = [grounded_relation(record, r) for r in relations]
                            # 현재 API 원문이 동일할 때만 수명을 갱신한다. 원문 없는 과거 판정은 30일 뒤 정리된다.
                            if relations is not None:
                                cache.set(
                                    relation_key,
                                    {
                                        "relations": relations,
                                        "keywords": keywords,
                                        "supplemental_sources": record.get(
                                            "supplemental_sources", []
                                        ),
                                        "link_candidates": record.get("link_candidates", []),
                                        "diagnostics": {
                                            k: result[k]
                                            for k in (
                                                "candidate_count",
                                                "supplemental_diagnostics",
                                                "relationship_version",
                                                "initial_relations",
                                            )
                                            if k in result
                                        },
                                    },
                                    days=min(
                                        relation_retention_days(record),
                                        1 / 24
                                        if not any(r["kind"] == "PAID" for r in relations)
                                        else 30,
                                    ),
                                )
                            if options.get("video_links_version") in {1, 2} and not any(
                                r["kind"] == "PAID" for r in relations
                            ):
                                try:
                                    transcript_fetch = None
                                    key = os.getenv("RESEARCH_TRANSCRIPT_API_KEY", "")
                                    provider = os.getenv("RESEARCH_TRANSCRIPT_PROVIDER", "youtube")
                                    if transcript_limit and (
                                        provider == "youtube" or (provider == "supadata" and key)
                                    ):

                                        def fetch_source(value):
                                            return (
                                                fetch_free_transcript(value, reserve_transcript)
                                                if provider == "youtube"
                                                else fetch_transcript(
                                                    value, key, reserve_transcript
                                                )
                                            )

                                        transcript_fetch = CachedTranscript(
                                            cache, fetch_source, provider
                                        )

                                    relations, link_review = refine_relationships(
                                        record,
                                        relations,
                                        llm,
                                        transcript_fetch,
                                        infer_promotions=options.get("video_links_version") == 2,
                                    )
                                    if (
                                        transcript_fetch is not None
                                        and transcript_fetch.last_status
                                    ):
                                        link_review["transcript_collection"] = (
                                            transcript_fetch.last_status
                                        )
                                    result["video_link_review"] = link_review
                                except (LLMError, ValueError) as exc:
                                    result["video_link_review"] = {
                                        "status": "UNRESOLVED",
                                        "reason": str(exc)
                                        if isinstance(exc, LLMError)
                                        else "invalid_link_review",
                                    }
                            if not relations:
                                result["reason"] = "advertiser_unidentified"
                            elif not any(r["kind"] in {"PAID", "AD_LINK"} for r in relations):
                                result["reason"] = "relationship_unconfirmed"
                            for relation in relations:
                                item = {
                                    "relation": relation,
                                    "relationship": relationship_attributes(relation["kind"]),
                                }
                                if keywords.get(canonical(relation["brand"])):
                                    item["keywords"] = keywords[canonical(relation["brand"])]
                                result["relations"].append(item)
                                try:
                                    if relation["kind"] in {"PAID", "AD_LINK"}:
                                        context = {
                                            "title": record.get("title", "")[:500],
                                            "advertising_excerpt": relation["excerpt"],
                                        }
                                        if relation["source_field"].startswith("video_link:"):
                                            finding = record["video_links"][
                                                int(relation["source_field"].split(":")[1])
                                            ]
                                            context["related_promotion_names"] = [
                                                m["brand"]
                                                for m in finding.get("related_promotions", [])
                                            ]
                                        link_leads = company_link_leads(record, relation["brand"])
                                        if link_leads:
                                            context["video_link_leads"] = link_leads
                                        company_key = "company:" + fingerprint(
                                            [
                                                canonical(relation["brand"]),
                                                context,
                                                MODEL,
                                                COMPANY_VERSION,
                                            ]
                                        )
                                        cached = cache.get(company_key)
                                        if cached is None:
                                            source_key = "verified-source:" + company_key
                                            source = cache.get(source_key)
                                            kwargs = {"context": context}
                                            if source:
                                                kwargs["verified_source"] = source
                                            company, blob = researcher.investigate(
                                                relation["brand"], **kwargs
                                            )
                                            cache.set(
                                                source_key,
                                                {
                                                    key: company[key]
                                                    for key in (
                                                        "website",
                                                        "source_url",
                                                        "legal_name",
                                                        "official_brand",
                                                        "_proof_snapshot",
                                                    )
                                                    if key in company
                                                },
                                                days=365,
                                            )
                                            cached = {
                                                "company": company,
                                                "logo_base64": base64.b64encode(blob).decode(),
                                            }
                                            cache.set(
                                                company_key,
                                                cached,
                                                days=30,
                                            )
                                        if "held_reason" in cached:
                                            result["reason"] = cached["held_reason"]
                                        else:
                                            item.update(cached)
                                except (LLMError, FetchError) as exc:
                                    result["reason"] = str(exc)
                                    if relation["kind"] in {"PAID", "AD_LINK"}:
                                        cache.set(
                                            company_key,
                                            {"held_reason": str(exc)},
                                            days=1 / 24
                                            if str(exc)
                                            in {
                                                "llm_request_failed",
                                                "network_error",
                                                "dns_timeout",
                                            }
                                            else 1,
                                        )
                        except (LLMError, FetchError) as exc:
                            result["reason"] = str(exc)
                    page["outbox"] = {"key": str(uuid.uuid4()), "result": result}
                    page["outbox_algorithm"] = CACHE_VERSION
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
        cache.set("watermark", {"covered_until": run["until"]}, days=3650)
        return "COMPLETE", ""
    except AutomaticBudgetExceeded:
        store.save_run(run)
        return "PARTIAL", "budget_exhausted"
    finally:
        llm.client.close()
        researcher.http.client.close()
