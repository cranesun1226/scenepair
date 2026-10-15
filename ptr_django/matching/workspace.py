"""협업 목록과 현황 패널에 공통으로 표시할 다음 행동을 계산한다."""

from .collaboration_state import is_closed_offer
from .models import MatchOffer, Submission

SCHEDULE_FIELDS = (
    "brief_due_at",
    "plan_due_at",
    "plan_review_due_at",
    "draft_due_at",
    "draft_review_due_at",
    "publication_due_at",
    "settlement_due_at",
)


def schedule_data(plan, side):
    if not plan:
        return None
    return {
        "version": plan.version,
        "confirmed": plan.confirmed,
        "business_approved": bool(plan.business_approved_at),
        "creator_approved": bool(plan.creator_approved_at),
        "mine_approved": bool(
            plan.business_approved_at if side == "business" else plan.creator_approved_at
        ),
        "note": plan.note,
        "created_at": plan.created_at,
        **{field: getattr(plan, field) for field in SCHEDULE_FIELDS},
    }


def _cached_list(obj, name):
    """prefetch된 목록을 파이썬 리스트로 돌려준다. 없으면 None이다."""
    cached = getattr(obj, "_prefetched_objects_cache", {}).get(name)
    return list(cached) if cached is not None else None


def current_schedule_plans(offer):
    plans = offer.schedule_plans.all()
    if offer.source in ("CREATOR_APPLIED", "CREATOR_PITCHED") and offer.share_consented_at:
        plans = plans.filter(created_at__gte=offer.share_consented_at)
    return plans


def schedule_state(offer, side):
    cached = _cached_list(offer, "schedule_plans")
    if cached is not None:
        if offer.source in ("CREATOR_APPLIED", "CREATOR_PITCHED") and offer.share_consented_at:
            cached = [plan for plan in cached if plan.created_at >= offer.share_consented_at]
        plans = sorted(cached, key=lambda plan: plan.version, reverse=True)
    else:
        query = current_schedule_plans(offer).order_by("-version")
        latest = query.first()
        effective = (
            latest
            if latest is None or latest.confirmed
            else query.filter(
                business_approved_at__isnull=False, creator_approved_at__isnull=False
            ).first()
        )
        plans = [plan for plan in (latest, effective) if plan is not None]
    effective = next((plan for plan in plans if plan.confirmed), None)
    pending = plans[0] if plans and not plans[0].confirmed else None
    return schedule_data(effective, side), schedule_data(pending, side)


def action(label, actor, due_at=None, key=""):
    result = {"label": label, "actor": actor, "due_at": due_at, "key": key}
    if due_at:
        result["due_label"] = (
            "진행 안내 예정"
            if actor == "operator"
            else "응답 기한"
            if key in {"shortlist", "select", "respond"}
            else f"{label} 기한"
        )
    return result


def _latest_brief(offer):
    if hasattr(offer, "_room_latest_brief"):
        return offer._room_latest_brief
    cached = _cached_list(offer, "briefs")
    if cached is not None:
        return max(cached, key=lambda brief: brief.version, default=None)
    return offer.briefs.order_by("-version").first()


def _latest_submission(offer, kind):
    cached = _cached_list(offer, "submissions")
    if cached is not None:
        rows = [item for item in cached if item.kind == kind]
        return max(rows, key=lambda item: item.version, default=None)
    return offer.submissions.filter(kind=kind).order_by("-version").first()


def offer_next_action(offer, side, effective=None, pending=None):
    """상태 전이의 주체를 하나로 요약한다. 기한은 양측 확인된 일정만 사용한다."""
    if is_closed_offer(offer):
        return action("진행 기록 확인", "none")
    if not offer.advertiser.linked_business_id:
        return action("기업 연락 진행", "operator", offer.next_update_at)
    if offer.status == MatchOffer.Status.APPLIED:
        if offer.source == "CREATOR_PITCHED":
            return action("역제안 검토", "business", offer.expires_at, "shortlist")
        return action("지원 검토", "business", offer.expires_at, "shortlist")
    if offer.status in (MatchOffer.Status.SENT, MatchOffer.Status.COUNTER):
        return action("제안 응답", "creator", offer.expires_at, "respond")
    if offer.status == MatchOffer.Status.INTERESTED:
        return action("후보 선택", "business", offer.expires_at, "select")
    if offer.status == MatchOffer.Status.SELECTED:
        has_terms = offer._has_terms if hasattr(offer, "_has_terms") else bool(offer.final_terms)
        if not has_terms:
            return action("최종 조건 제안", "business", key="propose_terms")
        if offer.business_approved_version != offer.terms_version:
            return action("최종 조건 확인", "business", key="approve_terms")
        if offer.creator_approved_version != offer.terms_version:
            return action("최종 조건 확인", "creator", key="approve_terms")
        return action("협업 시작 대기", "operator")
    if offer.status != MatchOffer.Status.CONFIRMED:
        return action("진행 기록 확인", "none")

    if pending:
        if not pending["business_approved"]:
            return action("새 일정안 확인", "business", key="approve_schedule")
        if not pending["creator_approved"]:
            return action("새 일정안 확인", "creator", key="approve_schedule")
    due = effective or {}
    brief = _latest_brief(offer)
    if not brief:
        return action("제작 가이드 전달", "business", due.get("brief_due_at"), "share_brief")
    if not brief.acknowledged_at:
        return action("제작 가이드 확인", "creator", key="acknowledge_brief")
    for kind, submit_field, review_field, label in (
        (Submission.Kind.PLAN, "plan_due_at", "plan_review_due_at", "기획안"),
        (Submission.Kind.DRAFT, "draft_due_at", "draft_review_due_at", "초안"),
    ):
        submission = _latest_submission(offer, kind)
        # 기획안은 합의된 일정이 있거나 이미 공유한 경우에만 이어간다.
        # 별도 기획안 없이 제작하는 협업은 초안 제출부터 시작한다.
        if (
            kind == Submission.Kind.PLAN
            and submission is None
            and not (due.get("plan_due_at") or due.get("plan_review_due_at"))
        ):
            continue
        if not submission or submission.status == Submission.Status.CHANGES_REQUESTED:
            result = action(f"{label} 제출", "creator", due.get(submit_field), "submit_work")
            result["submission_kind"] = kind
            return result
        if submission.status == Submission.Status.SUBMITTED:
            return action(f"{label} 검수", "business", due.get(review_field), "review")
    publication = getattr(offer, "publication", None)
    if not publication:
        return action("공개 링크 등록", "creator", due.get("publication_due_at"), "report_live")
    if not publication.confirmed_at:
        return action("공개 확인", "business", due.get("publication_due_at"), "verify_live")
    settlement = getattr(offer, "settlement", None)
    if not settlement or settlement.status == "PENDING":
        return action(
            "외부 지급 완료 보고", "business", due.get("settlement_due_at"), "report_settlement"
        )
    if settlement.status == "PAID":
        return action(
            "외부 지급 수령 확인", "creator", due.get("settlement_due_at"), "confirm_settlement"
        )
    return action("협업 완료 확인", "none")
