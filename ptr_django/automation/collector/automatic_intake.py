"""알려진 채널의 원문 확보 단계. 검색·댓글·LLM·공개 접수는 호출하지 않는다."""

from datetime import datetime, timedelta

from automation.collector.automatic_discovery import ready
from automation.collector.automatic_uploads import fresh_playlist, schedule_uploads, seed_channels
from automation.collector.research_store import stamp, utcnow


def collect_known_uploads(store, run, client, budget, cache, days, step, max_steps=None):
    # 한 수집 단계 동안 채널 집합/작업을 한 번 구성한다. SQLite는 기존
    # 단일 소유 스레드와 저장소 잠금 안에서만 사용한다.
    previous = run.get("uploads_intake", {})
    if (
        max_steps is not None
        and previous.get("prepared_at")
        and datetime.fromisoformat(previous["prepared_at"]) > utcnow() - timedelta(minutes=15)
    ):
        channels = set(previous["channel_ids"])
        prepared_at = previous["prepared_at"]
    else:
        channels = seed_channels(store, cache, run)
        schedule_uploads(store, run, cache, days, channels)
        prepared_at = stamp()
    intake = {"started_at": stamp(), "channels": len(channels), "phase": "collecting"}
    if max_steps is not None:
        intake.update(prepared_at=prepared_at, channel_ids=sorted(channels))
    run["uploads_intake"] = intake
    store.save_run(run)
    reason = ""
    attempts = 0
    while max_steps is None or attempts < max_steps:
        budget.check()
        pause = cache.get("youtube-pause:other")
        if pause:
            reason = pause["reason"]
            break
        before = budget.stats.get("discovery_steps", 0)
        result = step(store, run, client, budget, cache, days, channels, True)
        attempts += 1
        reason = result or reason
        if budget.stats.get("discovery_steps", 0) == before:
            # 일시 실패한 페이지를 제외하고 다른 채널은 계속 수집한다.
            # 진행이 없으면 다음 예약에서 저장된 커서/재시도 시각으로 재개한다.
            if result and result not in {"quotaExceeded", "dailyLimitExceeded"}:
                # channels circuit은 아직 메타데이터가 없는 채널에만 해당한다.
                # 이 시점에 선택 가능한 uploads 페이지가 없으면 재개를 기다린다.
                if result == "circuit_open" and not any(
                    ready(p) and fresh_playlist(cache.get("channel:" + p["channel_id"]))
                    for p in store.jobs(run["id"], "uploads:")
                ):
                    break
                continue
            break
    current_keys = {f"uploads:{channel}:backfill:initial:{days}" for channel in channels}
    pages = [page for page in store.jobs(run["id"], "uploads:") if page["key"] in current_keys]
    completed = sum(bool(p["done"]) for p in pages)
    pending = max(0, len(channels) - completed)
    intake.update(
        phase="waiting" if pending else "complete",
        finished_at=stamp(),
        completed_channels=completed,
        pending_channels=pending,
        reason=reason,
    )
    budget.stats["uploads_channels"] = len(channels)
    budget.stats["uploads_backfill_completed"] = intake["completed_channels"]
    budget.stats["uploads_backfill_pending"] = intake["pending_channels"]
    store.save_run(run)
    budget.check()
    return reason
