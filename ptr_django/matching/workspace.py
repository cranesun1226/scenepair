"""협업 목록과 현황 패널에 공통으로 표시할 다음 행동을 계산한다."""

from django.utils import timezone

from .models import Campaign, MatchOffer, Submission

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
        plans = list(current_schedule_plans(offer).order_by("-version"))
    effective = next((plan for plan in plans if plan.confirmed), None)
    pending = plans[0] if plans and not plans[0].confirmed else None
    return schedule_data(effective, side), schedule_data(pending, side)


def action(label, actor, due_at=None, key=""):
    return {"label": label, "actor": actor, "due_at": due_at, "key": key}


def _campaign_next_action_for_flags(campaign, has_applied, has_open, has_sent):
    if campaign.status == Campaign.Status.DRAFT:
        return action("의뢰서 작성", "business", key="compose")
    if campaign.status == Campaign.Status.NEEDS_INFO:
        return action("의뢰 조건 보완", "business", key="compose")
    if campaign.status in (Campaign.Status.CLOSED, Campaign.Status.COMPLETED):
        return action("진행 기록 확인", "none")
    if campaign.mode == Campaign.Mode.DIRECT:
        if campaign.status == Campaign.Status.AGREED:
            return action("협업 진행 확인", "none")
        if campaign.origin == Campaign.Origin.PITCH:
            if has_applied:
                return action("역제안 검토", "business", key="shortlist")
            if has_open:
                return action("역제안 협의 진행", "none")
            return action("역제안 종료 기록 확인", "none")
        if has_applied:
            return action("지원 검토", "business", key="shortlist")
        if has_sent:
            return action("제안 응답 대기", "none")
        if campaign.published_at:
            return action("지원 도착 대기", "none")
        return action("캠페인 공개", "business", key="publish")
    return action("포투런 진행 안내 대기", "operator", campaign.next_update_at)


def campaign_next_action(campaign):
    if campaign.status == Campaign.Status.DRAFT:
        return action("의뢰서 작성", "business", key="compose")
    if campaign.status == Campaign.Status.NEEDS_INFO:
        return action("의뢰 조건 보완", "business", key="compose")
    if campaign.status in (Campaign.Status.CLOSED, Campaign.Status.COMPLETED):
        return action("진행 기록 확인", "none")
    if campaign.mode == Campaign.Mode.DIRECT:
        if campaign.status == Campaign.Status.AGREED:
            return action("협업 진행 확인", "none")
        if campaign.origin == Campaign.Origin.PITCH:
            if campaign.offers.filter(status=MatchOffer.Status.APPLIED).exists():
                return action("역제안 검토", "business", key="shortlist")
            if campaign.offers.exclude(
                status__in=["DECLINED", "WITHDRAWN", "EXPIRED"]
            ).exists():
                return action("역제안 협의 진행", "none")
            return action("역제안 종료 기록 확인", "none")
        if campaign.offers.filter(status=MatchOffer.Status.APPLIED).exists():
            return action("지원 검토", "business", key="shortlist")
        if campaign.offers.filter(
            status=MatchOffer.Status.SENT, source="BUSINESS_SOURCED"
        ).exists():
            return action("제안 응답 대기", "none")
        if campaign.published_at:
            return action("지원 도착 대기", "none")
        return action("캠페인 공개", "business", key="publish")
    return action("포투런 진행 안내 대기", "operator", campaign.next_update_at)


def campaign_next_action_map(campaigns):
    """캠페인 목록의 다음 행동을 세 쿼리로 미리 계산한다. 목록 조회 전용이다."""
    campaigns = list(campaigns)
    direct = [
        campaign
        for campaign in campaigns
        if campaign.mode == Campaign.Mode.DIRECT
        and campaign.status
        not in (
            Campaign.Status.DRAFT,
            Campaign.Status.NEEDS_INFO,
            Campaign.Status.CLOSED,
            Campaign.Status.COMPLETED,
            Campaign.Status.AGREED,
        )
    ]
    ids = [campaign.pk for campaign in direct]
    applied, opened, sent = set(), set(), set()
    if ids:
        applied = set(
            MatchOffer.objects.filter(campaign_id__in=ids, status="APPLIED").values_list(
                "campaign_id", flat=True
            )
        )
        opened = set(
            MatchOffer.objects.filter(campaign_id__in=ids)
            .exclude(status__in=["DECLINED", "WITHDRAWN", "EXPIRED"])
            .values_list("campaign_id", flat=True)
        )
        sent = set(
            MatchOffer.objects.filter(
                campaign_id__in=ids, status="SENT", source="BUSINESS_SOURCED"
            ).values_list("campaign_id", flat=True)
        )
    return {
        campaign.pk: _campaign_next_action_for_flags(
            campaign,
            campaign.pk in applied,
            campaign.pk in opened,
            campaign.pk in sent,
        )
        for campaign in campaigns
    }


def _latest_brief(offer):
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
    if offer.campaign.status in (Campaign.Status.CLOSED, Campaign.Status.COMPLETED):
        return action("진행 기록 확인", "none")
    if offer.status in (MatchOffer.Status.APPLIED, MatchOffer.Status.SENT, MatchOffer.Status.COUNTER, MatchOffer.Status.INTERESTED) and offer.expires_at <= timezone.now():
        return action("진행 기록 확인", "none")
    if offer.status == MatchOffer.Status.APPLIED:
        if offer.source == "CREATOR_PITCHED":
            return action("역제안 검토", "business", offer.expires_at, "shortlist")
        return action("지원 검토", "business", offer.expires_at, "shortlist")
    if offer.status in (MatchOffer.Status.SENT, MatchOffer.Status.COUNTER):
        return action("제안 응답", "creator", offer.expires_at, "respond")
    if offer.status == MatchOffer.Status.INTERESTED:
        return action("후보 선택", "business", offer.expires_at, "select")
    if offer.status == MatchOffer.Status.SELECTED:
        if not offer.final_terms:
            if offer.campaign.mode == "DIRECT":
                return action("최종 조건 제안", "business", key="propose_terms")
            return action("최종 조건 안내 대기", "operator")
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
        return action("제작 가이드 확인", "creator", due.get("brief_due_at"), "acknowledge_brief")
    for kind, submit_field, review_field, label in (
        (Submission.Kind.PLAN, "plan_due_at", "plan_review_due_at", "기획안"),
        (Submission.Kind.DRAFT, "draft_due_at", "draft_review_due_at", "초안"),
    ):
        submission = _latest_submission(offer, kind)
        if not submission or submission.status == Submission.Status.CHANGES_REQUESTED:
            return action(f"{label} 제출", "creator", due.get(submit_field), "submit_work")
        if submission.status == Submission.Status.SUBMITTED:
            return action(f"{label} 검수", "business", due.get(review_field), "review")
    publication = getattr(offer, "publication", None)
    if not publication:
        return action("공개 링크 등록", "creator", due.get("publication_due_at"), "report_live")
    if not publication.confirmed_at:
        return action("공개 확인", "business", due.get("publication_due_at"), "verify_live")
    settlement = getattr(offer, "settlement", None)
    if not settlement or settlement.status == "PENDING":
        return action("외부 지급 완료 보고", "business", due.get("settlement_due_at"), "report_settlement")
    if settlement.status == "PAID":
        return action("외부 지급 수령 확인", "creator", due.get("settlement_due_at"), "confirm_settlement")
    return action("협업 완료 확인", "none")
