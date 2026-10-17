"""원문과 공개 관계를 분리한 30일 고유 영상 집계. 호출 원장은 변경하지 않는다."""

from datetime import datetime, timedelta

from automation.automatic_contract import video_language
from automation.collector.research_store import utcnow

INTAKE_REASONS = {
    "eligible",
    "unavailable",
    "paid_marker_unknown",
    "not_paid",
    "outside_window",
    "language_uncertain",
    "outside_language",
    "below_views",
}
LOCAL_SUPPLY_COUNTERS = {
    "youtube_comment_calls",
    "youtube_acquisition_calls",
    "supply_funnel",
    "recovery_scheduled",
    "analysis_processed",
    "source_deferred_results",
    "newly_public_videos",
    "updated_public_videos",
    "new_relations",
    "detail_cache_hits",
    "detail_requested_ids",
    *("search_new_ids_" + order for order in ("date", "relevance", "viewCount")),
    *(route + "_" + reason for route in ("search", "uploads") for reason in INTAKE_REASONS),
}


def intake_reason(record, options):
    if not record.get("available"):
        return "unavailable"
    if record.get("paid_promotion") is not True:
        return "paid_marker_unknown" if record.get("paid_promotion") is None else "not_paid"
    if options.get("since"):
        try:
            published = datetime.fromisoformat(record["published_at"].replace("Z", "+00:00"))
            if (
                not datetime.fromisoformat(options["since"])
                <= published
                <= datetime.fromisoformat(options["until"])
            ):
                return "outside_window"
        except (KeyError, TypeError, ValueError):
            return "outside_window"
    if record.get("published_at") and datetime.fromisoformat(
        record["published_at"].replace("Z", "+00:00")
    ) < utcnow() - timedelta(days=options.get("days", 90)):
        return "outside_window"
    if options.get("target_language", "ko") == "ko":
        language = video_language(record)
        if language != "confirmed":
            return "language_uncertain" if language == "uncertain" else "outside_language"
    if record.get("views", 0) < options.get("min_views", 0):
        return "below_views"
    return "eligible"


def observe(store, record, stage, state, reason=""):
    fetched = record["fetched_at"]
    store.connection.execute(
        "INSERT INTO supply_funnel VALUES (?,?,?,?,?,?) "
        "ON CONFLICT(video_id,stage) DO UPDATE SET state=excluded.state,"
        "reason=excluded.reason,fetched_at=excluded.fetched_at,expires_at=excluded.expires_at "
        "WHERE excluded.fetched_at>=supply_funnel.fetched_at",
        (
            record["video_id"],
            stage,
            state,
            reason,
            fetched,
            (datetime.fromisoformat(fetched) + timedelta(days=30)).isoformat(),
        ),
    )
    store.connection.commit()


def record_intake(store, records, route, options, stats):
    for record in records:
        store.save_video(record)
        reason = intake_reason(record, options)
        state = (
            "acquired"
            if record.get("available") and record.get("paid_promotion") is True
            else "excluded"
        )
        observe(store, record, route, state, reason)
        counter = route + "_" + reason
        stats[counter] = stats.get(counter, 0) + 1


def totals(store):
    return [
        {"stage": stage, "state": state, "reason": reason, "videos": count}
        for stage, state, reason, count in store.connection.execute(
            "SELECT stage,state,reason,count(*) FROM supply_funnel WHERE expires_at>? "
            "GROUP BY stage,state,reason ORDER BY stage,state,reason",
            (utcnow().isoformat(),),
        )
    ]
