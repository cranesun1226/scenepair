"""권한 범위 안에서 목록의 식별자만 페이지화하고 선택된 행의 요약을 읽는다."""

import hashlib
import uuid
from datetime import datetime
from types import SimpleNamespace

from django.core import signing
from django.core.exceptions import ValidationError
from django.db.models import (
    BooleanField,
    Case,
    CharField,
    Count,
    Exists,
    F,
    FilteredRelation,
    OuterRef,
    Q,
    Subquery,
    Value,
    When,
)
from django.db.models.functions import Cast, Coalesce, Substr
from django.utils import timezone
from django.views.decorators.http import require_GET

from config.performance import JsonResponse

from .api import surface_api
from .collaboration_state import (
    EXPIRING_OFFER_STATUSES,
    closed_offer_q,
    history_label,
    history_label_expression,
    offer_group_expression,
)
from .constants import PPL_TYPES
from .models import (
    Brief,
    ChatArchive,
    ChatPin,
    CollaborationProfile,
    InquiryThread,
    MatchOffer,
    Message,
    RoomReadCursor,
    SchedulePlan,
    Submission,
)
from .views import (
    business_offer_access_q,
    get_offer,
    offer_data,
    require_console_access,
)
from .workspace import offer_next_action, schedule_data

GROUPS = ("active", "before", "history")
STAGES = {
    "APPLIED": ("검토 대기", "info"),
    "SENT": ("응답 대기", "warn"),
    "COUNTER": ("조율 중", "warn"),
    "INTERESTED": ("협의 중", "info"),
    "SELECTED": ("조건 확정 중", "info"),
    "CONFIRMED": ("진행 중", "success"),
}


def message_annotations(user, parent):
    latest = Message.objects.filter(**{parent: OuterRef("pk")}).order_by("-id")
    preview = (
        Case(
            When(text="", then=Value("파일을 보냈습니다")),
            default=Substr("text", 1, 80),
            output_field=CharField(),
        )
        if parent == "inquiry"
        else Case(
            When(
                Q(text="", payload__files__isnull=False) & ~Q(payload__files=[]),
                then=Value("파일을 보냈습니다"),
            ),
            default=Substr("text", 1, 80),
            output_field=CharField(),
        )
    )
    cursor = RoomReadCursor.objects.filter(**{parent: OuterRef(OuterRef("pk"))}, user=user).values(
        "last_read_id"
    )[:1]
    unread = (
        Message.objects.filter(**{parent: OuterRef("pk")}, id__gt=Coalesce(Subquery(cursor), 0))
        .exclude(author=user)
        .order_by()
        .values(f"{parent}_id")
        .annotate(n=Count("pk"))
        .values("n")
    )
    return {
        "_preview": Coalesce(
            Subquery(latest.annotate(preview=preview).values("preview")[:1]), Value("")
        ),
        "_last_at": Subquery(latest.values("created_at")[:1]),
        "_last_text_side": Subquery(latest.filter(kind="TEXT").values("side")[:1]),
        "_unread": Coalesce(Subquery(unread), 0),
        "_has_text": Exists(Message.objects.filter(**{parent: OuterRef("pk")}, kind="TEXT")),
        "_pinned": Exists(ChatPin.objects.filter(**{parent: OuterRef("pk")}, user=user)),
    }


def offer_annotations(user, side):
    brief = Brief.objects.filter(offer=OuterRef("pk")).order_by("-version")
    submission = Submission.objects.filter(offer=OuterRef("pk")).order_by("-version")
    schedule = (
        SchedulePlan.objects.filter(offer=OuterRef("pk"))
        .exclude(
            offer__source__in=["CREATOR_APPLIED", "CREATOR_PITCHED"],
            offer__share_consented_at__isnull=False,
            created_at__lt=F("offer__share_consented_at"),
        )
        .order_by("-version")
    )
    effective_schedule = schedule.filter(
        business_approved_at__isnull=False, creator_approved_at__isnull=False
    )
    participating = Exists(
        CollaborationProfile.objects.filter(
            channel=OuterRef("channel_id"), consented_at__isnull=False, prices__isnull=False
        )
    )
    return {
        **message_annotations(user, "offer"),
        "_operator_preview": Substr("operator_note", 1, 80),
        "_channel_title": F("channel__metadata__title"),
        "_channel_thumbnail": F("channel__metadata__thumbnail"),
        "_kind": Value("offer"),
        "_brief_id": Subquery(brief.values("pk")[:1]),
        "_brief_ack": Subquery(brief.values("acknowledged_at")[:1]),
        "_plan_status": Subquery(submission.filter(kind="PLAN").values("status")[:1]),
        "_draft_status": Subquery(submission.filter(kind="DRAFT").values("status")[:1]),
        "_schedule_id": Subquery(schedule.values("pk")[:1]),
        "_effective_id": Subquery(effective_schedule.values("pk")[:1]),
        "_plan_required": Coalesce(
            Subquery(
                effective_schedule.annotate(
                    requires_plan=Case(
                        When(
                            Q(plan_due_at__isnull=False) | Q(plan_review_due_at__isnull=False),
                            then=Value(True),
                        ),
                        default=Value(False),
                        output_field=BooleanField(),
                    )
                ).values("requires_plan")[:1]
            ),
            Value(False),
        ),
        "_schedule_b": Subquery(schedule.values("business_approved_at")[:1]),
        "_schedule_c": Subquery(schedule.values("creator_approved_at")[:1]),
        "_participating": participating,
        "_has_terms": Case(
            When(final_terms="", then=Value(False)),
            default=Value(True),
            output_field=BooleanField(),
        ),
        "_known": Value(True)
        if side == "creator"
        else Case(
            When(source="BUSINESS_SOURCED", then=Value(True)),
            When(
                participating
                & Q(
                    share_consented_at__isnull=False,
                    channel__status="CONNECTED",
                    advertiser__linked_business__status="REVIEW_APPROVED",
                ),
                then=Value(True),
            ),
            default=Value(False),
            output_field=BooleanField(),
        ),
    }


def action_rules():
    """필터용 주체·라벨. 응답은 공통 offer_next_action으로 계산해 회귀 검사로 대조한다."""
    ended = closed_offer_q()
    return [
        (ended, "none", "진행 기록 확인"),
        (Q(advertiser__linked_business__isnull=True), "operator", "기업 연락 진행"),
        (Q(status="APPLIED", source="CREATOR_PITCHED"), "business", "역제안 검토"),
        (Q(status="APPLIED"), "business", "지원 검토"),
        (Q(status__in=["SENT", "COUNTER"]), "creator", "제안 응답"),
        (Q(status="INTERESTED"), "business", "후보 선택"),
        (Q(status="SELECTED", _has_terms=False), "business", "최종 조건 제안"),
        (
            Q(status="SELECTED") & ~Q(business_approved_version=F("terms_version")),
            "business",
            "최종 조건 확인",
        ),
        (
            Q(status="SELECTED") & ~Q(creator_approved_version=F("terms_version")),
            "creator",
            "최종 조건 확인",
        ),
        (Q(status="SELECTED"), "operator", "협업 시작 대기"),
        (~Q(status="CONFIRMED"), "none", "진행 기록 확인"),
        (Q(_schedule_id__isnull=False, _schedule_b__isnull=True), "business", "새 일정안 확인"),
        (Q(_schedule_id__isnull=False, _schedule_c__isnull=True), "creator", "새 일정안 확인"),
        (Q(_brief_id__isnull=True), "business", "제작 가이드 전달"),
        (Q(_brief_ack__isnull=True), "creator", "제작 가이드 확인"),
        (
            Q(_plan_status__isnull=True, _plan_required=True) | Q(_plan_status="CHANGES_REQUESTED"),
            "creator",
            "기획안 제출",
        ),
        (Q(_plan_status="SUBMITTED"), "business", "기획안 검수"),
        (
            Q(_draft_status__isnull=True) | Q(_draft_status="CHANGES_REQUESTED"),
            "creator",
            "초안 제출",
        ),
        (Q(_draft_status="SUBMITTED"), "business", "초안 검수"),
        (Q(publication__isnull=True), "creator", "공개 링크 등록"),
        (Q(publication__confirmed_at__isnull=True), "business", "공개 확인"),
        (
            Q(settlement__isnull=True) | Q(settlement__status="PENDING"),
            "business",
            "외부 지급 완료 보고",
        ),
        (Q(settlement__status="PAID"), "creator", "외부 지급 수령 확인"),
    ]


def attention_conditions(side, parent):
    opened = ~Q(_group="history")
    return {
        "mine": opened & (Q(_actor=side) if parent == "offer" else Q(_unread__gt=0)),
        "unread": Q(_unread__gt=0),
        "waiting": opened
        & (
            Q(_actor__in=["operator", "creator" if side == "business" else "business"])
            if parent == "offer"
            else Q(_last_text_side=side)
        ),
    }


def filter_attention(offers, inquiries, side, attention):
    if attention not in {"mine", "unread", "waiting"}:
        raise ValidationError("업무 목록 구분을 확인해 주세요.")
    return (
        offers.filter(attention_conditions(side, "offer")[attention]),
        inquiries.filter(attention_conditions(side, "inquiry")[attention]),
    )


def queries(user, side, params, *, include_archived=False):
    offers = MatchOffer.objects.filter(
        Q(advertiser__linked_business__user=user) & business_offer_access_q()
        if side == "business"
        else Q(channel__user=user) & ~Q(status="DRAFT")
    ).annotate(**offer_annotations(user, side))
    offers = offers.annotate(
        _group=offer_group_expression(),
        _activity=Coalesce("_last_at", "updated_at"),
    )
    offers = offers.alias(
        _actor=Case(
            *[When(rule, then=Value(actor)) for rule, actor, _ in action_rules()],
            default=Value("none"),
        ),
        _action_label=Case(
            *[When(rule, then=Value(label)) for rule, _, label in action_rules()],
            default=Value("협업 완료 확인"),
        ),
    )
    inquiries = (
        InquiryThread.objects.filter(
            **{"advertiser__linked_business__user" if side == "business" else "channel__user": user}
        )
        .exclude(status="LINKED")
        .annotate(**message_annotations(user, "inquiry"), _kind=Value("inquiry"))
    )
    inquiries = inquiries.annotate(
        _group=Case(
            When(
                Q(status="OPEN")
                & (
                    Q(replied_at__isnull=False)
                    | Q(expires_at__isnull=True)
                    | Q(expires_at__gt=timezone.now())
                ),
                then=Value("before"),
            ),
            default=Value("history"),
        ),
        _activity=Coalesce("_last_at", "updated_at"),
    )
    offers = offers.annotate(
        _archived=Exists(ChatArchive.objects.filter(offer=OuterRef("pk"), user=user, surface=side))
    )
    inquiries = inquiries.annotate(
        _archived=Exists(
            ChatArchive.objects.filter(inquiry=OuterRef("pk"), user=user, surface=side)
        )
    )
    if (
        not include_archived
        and not params.get("thread")
        and not (
            params.get("view") == "overview"
            and params.get("attention") == "mine"
            and params.get("archived") != "1"
        )
    ):
        for_archive = params.get("archived") == "1"
        offers = offers.filter(_archived=for_archive)
        inquiries = inquiries.filter(_archived=for_archive)
    if params.get("mine") == "1":
        offers = offers.filter(_actor=side).exclude(_group="history")
        inquiries = inquiries.filter(_unread__gt=0)
    if params.get("unread") == "1":
        offers, inquiries = offers.filter(_unread__gt=0), inquiries.filter(_unread__gt=0)
    term = (params.get("q") or "").strip()[:120]
    if term:
        title = Cast("channel__metadata__title", CharField())
        offers = offers.alias(
            _title=Case(
                When(_known=True, then=Coalesce(title, Value("공유 승인 대기"))),
                default=Value("공유 승인 대기"),
            )
        )
        common = (
            Q(advertiser__name__icontains=term) if side == "creator" else Q(_title__icontains=term)
        )
        result = history_label_expression()
        stages = [When(_group="history", then=result)]
        if side == "creator":
            stages += [
                When(status="APPLIED", responded_at__isnull=False, then=Value("기업 응답 확인")),
                When(
                    status="APPLIED",
                    delivered_at__isnull=False,
                    then=Value("기업에 제안 전달 완료"),
                ),
                When(status="APPLIED", then=Value("제안 접수")),
            ]
        stages += [
            When(status="CONFIRMED", progress=code, then=Value(label))
            for code, label in MatchOffer.Progress.choices
        ]
        stages += [When(status=status, then=Value(label)) for status, (label, _) in STAGES.items()]
        stage = Case(*stages, default=Value("종료"))
        ppl = Case(
            *[When(ppl_type=code, then=Value(value["label"])) for code, value in PPL_TYPES.items()],
            default=Value("협업 제안"),
        )
        subtitle = (
            Case(When(product_name="", then=ppl), default=F("product_name"))
            if side == "business"
            else F("product_name")
        )
        offers = offers.alias(_stage=stage, _subtitle=subtitle).filter(
            common
            | Q(_subtitle__icontains=term)
            | (Q(channel__metadata__title__icontains=term) if side == "creator" else Q(pk__in=[]))
            | Q(_stage__icontains=term)
            | Q(_action_label__icontains=term)
        )
        inquiry_stage = Case(
            When(_group="history", then=Value("문의 종료")),
            When(replied_at__isnull=False, then=Value("문의 중")),
            default=Value("응답 대기"),
        )
        inquiry_subtitle = Case(
            *[When(ppl_type=code, then=Value(value["label"])) for code, value in PPL_TYPES.items()],
            default=Value("협업 문의"),
        )
        inquiries = inquiries.alias(_stage=inquiry_stage, _subtitle=inquiry_subtitle).filter(
            (
                Q(advertiser__name__icontains=term)
                if side == "creator"
                else Q(channel__metadata__title__icontains=term)
            )
            | Q(_stage__icontains=term)
            | Q(_subtitle__icontains=term)
        )
    if params.get("attention"):
        offers, inquiries = filter_attention(offers, inquiries, side, params["attention"])
    return offers, inquiries


def total_unread(query, user, parent):
    """허용된 방의 메시지를 한 번 집계한다. 방마다 COUNT 서브쿼리를 실행하지 않는다."""
    cursor_path = f"{parent}__read_cursors"
    return (
        Message.objects.filter(**{f"{parent}__in": query.order_by().values("pk")})
        .exclude(author=user)
        .alias(_reader=FilteredRelation(cursor_path, condition=Q(**{f"{cursor_path}__user": user})))
        .annotate(_last_read=Coalesce(F("_reader__last_read_id"), 0))
        .filter(id__gt=F("_last_read"))
        .count()
    )


def summaries(candidates, user, side):
    offer_ids = [item["pk"] for item in candidates if item["_kind"] == "offer"]
    inquiry_ids = [item["pk"] for item in candidates if item["_kind"] == "inquiry"]
    fields = [
        "id",
        "advertiser_id",
        "channel_id",
        "status",
        "source",
        "ppl_type",
        "product_name",
        "progress",
        "next_update_at",
        "updated_at",
        "expires_at",
        "closed_at",
        "delivered_at",
        "responded_at",
        "terms_version",
        "business_approved_version",
        "creator_approved_version",
        "share_consented_at",
        "chat_session_id",
        "advertiser__id",
        "advertiser__name",
        "advertiser__linked_business_id",
        "advertiser__logo__id",
        "advertiser__logo__version",
        "channel__id",
        "publication__id",
        "publication__confirmed_at",
        "settlement__id",
        "settlement__status",
    ]
    offers = (
        list(
            MatchOffer.objects.filter(pk__in=offer_ids)
            .annotate(**offer_annotations(user, side))
            .select_related("advertiser__logo", "channel", "publication", "settlement")
            .only(*fields)
        )
        if offer_ids
        else []
    )
    schedule_ids = {
        pk for offer in offers for pk in [offer._schedule_id, offer._effective_id] if pk is not None
    }
    schedules = SchedulePlan.objects.filter(pk__in=schedule_ids).defer("note").in_bulk()
    for schedule in schedules.values():
        schedule.note = ""  # 목록에서 메모 본문을 읽지 않는다.
    from .advertisers import logo_url
    from .inquiries import inquiry_data, visible

    data = {}
    for offer in offers:
        offer._prefetched_objects_cache = {
            "briefs": [SimpleNamespace(version=0, acknowledged_at=offer._brief_ack)]
            if offer._brief_id
            else [],
            "submissions": [
                SimpleNamespace(kind=kind, version=0, status=status)
                for kind, status in [("PLAN", offer._plan_status), ("DRAFT", offer._draft_status)]
                if status is not None
            ],
        }
        effective = schedules.get(offer._effective_id)
        latest = schedules.get(offer._schedule_id)
        action = offer_next_action(
            offer,
            side,
            schedule_data(effective, side),
            schedule_data(latest, side) if latest and not latest.confirmed else None,
        )
        candidate = next(
            item for item in candidates if item["_kind"] == "offer" and item["pk"] == offer.pk
        )
        section = candidate["_group"]
        result = history_label(offer)
        stage, tone = STAGES.get(offer.status, (offer.get_status_display(), "neutral"))
        if section == "history":
            stage, tone = result, "neutral"
        elif side == "creator" and offer.status == "APPLIED":
            stage = (
                "기업 응답 확인"
                if offer.responded_at
                else "기업에 제안 전달 완료"
                if offer.delivered_at
                else "제안 접수"
            )
        elif offer.status == "CONFIRMED":
            stage = offer.get_progress_display()
        metadata = (
            {
                "title": offer._channel_title or "공유 승인 대기",
                "thumbnail": offer._channel_thumbnail,
            }
            if offer._known
            else {}
        )
        ref = f"offer:{offer.pk}"
        data[ref] = {
            "id": ref,
            "session_id": str(offer.chat_session_id) if offer.chat_session_id else None,
            "kind": "offer",
            "section": section,
            "title": metadata.get("title", "공유 승인 대기")
            if side == "business"
            else offer.advertiser.name,
            "subtitle": offer.product_name
            or (PPL_TYPES.get(offer.ppl_type, {}).get("label") or "협업 제안")
            if side == "business"
            else " · ".join(
                filter(None, [offer.product_name, metadata.get("title", "공유 승인 대기")])
            ),
            "image": metadata.get("thumbnail")
            if side == "business"
            else logo_url(offer.advertiser, side),
            "company": side == "creator",
            "status": offer.status,
            "stage": stage,
            "stage_tone": tone,
            "result": result if section == "history" else "",
            "mine": section != "history" and action["actor"] == side,
            "due_at": None
            if section == "history"
            else action["due_at"]
            or (offer.expires_at if offer.status in EXPIRING_OFFER_STATUSES else None),
            "last_text": offer._preview or offer._operator_preview or offer.get_status_display(),
            "last_at": offer._last_at or offer.updated_at,
            "unread": offer._unread,
            "next_action": action,
            "pinned": candidate["_pinned"],
            "archived": candidate["_archived"],
        }
    if inquiry_ids:
        for inquiry in (
            visible(user, side, summary=True)
            .filter(pk__in=inquiry_ids)
            .annotate(**message_annotations(user, "inquiry"), _session_id=F("chat_session_id"))
        ):
            inquiry._last_text = inquiry._preview if inquiry._last_at else None
            payload = inquiry_data(inquiry, user)
            candidate = next(
                item
                for item in candidates
                if item["_kind"] == "inquiry" and item["pk"] == inquiry.pk
            )
            ref = f"inquiry:{inquiry.pk}"
            opened = payload["open"]
            data[ref] = {
                "id": ref,
                "session_id": str(inquiry._session_id) if inquiry._session_id else None,
                "kind": "inquiry",
                "section": candidate["_group"],
                "title": payload["channel_title"]
                if side == "business"
                else payload["company_name"],
                "subtitle": " · ".join(
                    filter(
                        None,
                        [
                            payload["ppl_type_label"] or "협업 문의",
                            payload["channel_title"] if side == "creator" else "",
                        ],
                    )
                ),
                "image": payload["channel_thumbnail"]
                if side == "business"
                else payload["company_logo_url"],
                "company": side == "creator",
                "status": inquiry.status,
                "stage": ("문의 중" if inquiry.replied_at else "응답 대기")
                if opened
                else "문의 종료",
                "stage_tone": "info" if opened else "neutral",
                "result": "" if opened else "문의 종료",
                "mine": inquiry._unread > 0,
                "due_at": None,
                "last_text": inquiry._preview,
                "last_at": inquiry._last_at or inquiry.updated_at,
                "unread": inquiry._unread,
                "next_action": {
                    "label": "새 문의 확인"
                    if opened and inquiry._unread
                    else "응답 대기"
                    if opened and inquiry._last_text_side == side
                    else "문의 이어가기"
                    if opened
                    else "문의 기록 확인",
                    "actor": side
                    if opened and inquiry._unread
                    else ("creator" if side == "business" else "business")
                    if opened and inquiry._last_text_side == side
                    else "none",
                    "due_at": None,
                    "key": "",
                },
                "pinned": candidate["_pinned"],
                "archived": candidate["_archived"],
            }
    return [data[f"{item['_kind']}:{item['pk']}"] for item in candidates]


def workspace_view(side):
    @surface_api(side)
    @require_GET
    def view(request):
        require_console_access(request.user, side)
        params = request.GET
        if params.get("sessions") == "resolve":
            from .chat_sessions import ensure

            ensure(request.user, side)
        if params.get("sessions") == "1" or params.get("thread", "").startswith("session:"):
            from .chat_sessions import workspace

            return workspace(request, side)
        mode = params.get("view", "overview")
        if mode not in {"overview", "sidebar"}:
            raise ValidationError("목록 보기를 확인해 주세요.")
        limit = min(max(int(params.get("limit", 20)), 1), 50)
        if (
            mode == "overview"
            and params.get("counts_only") == "1"
            and params.get("tab_counts") == "1"
        ):
            # Two scalar aggregates; never hydrate rows, messages, files or room context.
            totals = {"mine": 0, "archived": 0}
            for query, parent in zip(
                queries(request.user, side, {"view": "overview"}, include_archived=True),
                ("offer", "inquiry"),
            ):
                result = query.aggregate(
                    mine=Count("pk", filter=attention_conditions(side, parent)["mine"]),
                    archived=Count("pk", filter=Q(_archived=True)),
                )
                for key in totals:
                    totals[key] += result[key]
            return JsonResponse(
                {
                    "tab_counts": totals,
                    "counts": {
                        "queue": totals["archived" if params.get("archived") == "1" else "mine"]
                    },
                    "attention_counts": {"mine": totals["mine"]},
                }
            )
        offers, inquiries = queries(request.user, side, params)
        if mode == "sidebar" and params.get("queue") == "1":
            offers = offers.annotate(_pinned=Value(False, output_field=BooleanField()))
            inquiries = inquiries.annotate(_pinned=Value(False, output_field=BooleanField()))
        if params.get("thread"):
            kind, _, raw = params["thread"].partition(":")
            if kind not in {"offer", "inquiry"}:
                raise ValueError
            query = offers if kind == "offer" else inquiries
            candidates = list(
                query.filter(pk=uuid.UUID(raw)).values(
                    "pk", "_kind", "_group", "_pinned", "_activity", "_archived"
                )
            )
            if not candidates:
                raise MatchOffer.DoesNotExist
            return JsonResponse({"items": summaries(candidates, request.user, side)})
        attention_counts = {}
        if params.get("attention") or params.get("attention_counts") == "1":
            base = params.copy()
            base.pop("attention", None)
            for query, parent in zip(queries(request.user, side, base), ("offer", "inquiry")):
                totals = query.aggregate(
                    **{
                        key: Count("pk", filter=rule)
                        for key, rule in attention_conditions(side, parent).items()
                    }
                )
                for key, value in totals.items():
                    attention_counts[key] = attention_counts.get(key, 0) + value
        counts = {group: 0 for group in GROUPS}
        if mode == "sidebar":
            counts["pinned"] = 0
        unread = total_unread(offers, request.user, "offer") + total_unread(
            inquiries, request.user, "inquiry"
        )
        for query in (offers, inquiries):
            for row in query.order_by().values("_group", "_pinned").annotate(total=Count("pk")):
                key = "pinned" if mode == "sidebar" and row["_pinned"] else row["_group"]
                counts[key] += row["total"]
        if params.get("queue") == "1":
            counts["queue"] = sum(counts.values())
        if params.get("counts_only") == "1":
            return JsonResponse(
                {
                    "counts": counts,
                    "unread": unread,
                    "attention_counts": attention_counts,
                }
            )
        group = params.get("group")
        if group and group not in counts:
            raise ValidationError("목록 구분을 확인해 주세요.")
        if params.get("cursor") and not group:
            raise ValidationError("목록 구분을 확인해 주세요.")
        groups = (
            [group]
            if group
            else (
                ["queue"]
                if params.get("queue") == "1"
                else ["pinned", "active", "before", "history"]
                if mode == "sidebar" and params.get("q", "").strip()
                else ["pinned", "active", "before"]
                if mode == "sidebar"
                else list(GROUPS)
            )
        )
        pages = {}
        all_candidates = []
        for key in groups:
            scoped = []
            salt = (
                f"workspace-v1:{side}:{request.user.pk}:"
                + hashlib.sha256(
                    str(
                        (
                            mode,
                            key,
                            params.get("q", ""),
                            params.get("mine", ""),
                            params.get("unread", ""),
                            params.get("attention", ""),
                            params.get("archived", ""),
                        )
                    ).encode()
                ).hexdigest()
            )
            cursor = None
            if params.get("cursor"):
                try:
                    pin, at, kind, raw = signing.loads(params["cursor"], salt=salt, max_age=900)
                    cursor = (bool(pin), datetime.fromisoformat(at), kind, uuid.UUID(raw))
                    if kind not in {"offer", "inquiry"} or timezone.is_naive(cursor[1]):
                        raise ValueError
                except (signing.BadSignature, ValueError, TypeError):
                    raise ValidationError("목록이 변경됐습니다. 다시 불러와 주세요.") from None
            for query in (offers, inquiries):
                current = (
                    query
                    if key == "queue"
                    else query.filter(_pinned=True)
                    if key == "pinned"
                    else query.filter(_group=key)
                )
                if mode == "sidebar" and key not in {"pinned", "queue"}:
                    current = current.filter(_pinned=False)
                if cursor:
                    pin, at, kind, raw = cursor
                    current = current.filter(
                        Q(_pinned__lt=pin)
                        | Q(_pinned=pin, _activity__lt=at)
                        | Q(_pinned=pin, _activity=at, _kind__lt=kind)
                        | Q(_pinned=pin, _activity=at, _kind=kind, pk__lt=raw)
                    )
                scoped.append(
                    current.order_by().values(
                        "pk", "_kind", "_group", "_pinned", "_activity", "_archived"
                    )
                )
            rows = list(
                scoped[0]
                .union(scoped[1], all=True)
                .order_by("-_pinned", "-_activity", "-_kind", "-pk")[: limit + 1]
            )
            next_cursor = None
            if len(rows) > limit:
                last = rows[limit - 1]
                next_cursor = signing.dumps(
                    [
                        last["_pinned"],
                        last["_activity"].isoformat(),
                        last["_kind"],
                        str(last["pk"]),
                    ],
                    salt=salt,
                    compress=True,
                )
            candidates = rows[:limit]
            all_candidates.extend(candidates)
            pages[key] = {
                "count": counts[key],
                "next_cursor": next_cursor,
                "refs": [f"{row['_kind']}:{row['pk']}" for row in candidates],
            }
        items = {row["id"]: row for row in summaries(all_candidates, request.user, side)}
        for page in pages.values():
            page["items"] = [items[ref] for ref in page.pop("refs")]
        return JsonResponse(
            {
                "groups": pages,
                "counts": counts,
                "unread": unread,
                "attention_counts": attention_counts,
                "archive_supported": True,
            }
        )

    return view


def offer_detail_view(side):
    @surface_api(side)
    @require_GET
    def view(request, offer_id):
        require_console_access(request.user, side)
        offer = get_offer(request, offer_id, side)
        return JsonResponse({"offer": offer_data(offer, side, request.user)})

    return view
