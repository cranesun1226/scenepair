"""각 진입점에서 본인의 광고주·협업·제안만 읽고 변경한다."""

import asyncio
import hashlib
import json
import time
import uuid
from datetime import timedelta
from functools import wraps
from importlib import import_module
from types import SimpleNamespace

from asgiref.sync import sync_to_async
from django.conf import settings
from django.contrib.auth import get_user, logout
from django.core import signing
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import IntegrityError, close_old_connections, transaction
from django.db.models import (
    Case,
    Exists,
    F,
    FloatField,
    Max,
    OuterRef,
    Prefetch,
    Q,
    Subquery,
    Sum,
    When,
)
from django.http import (
    HttpResponse,
    HttpResponseNotAllowed,
    JsonResponse,
    StreamingHttpResponse,
)
from django.middleware.csrf import get_token
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import (
    require_GET,
    require_http_methods,
    require_POST,
)

from accounts import kakao
from accounts import views as accounts
from config.analytics import capture_event, current_analytics_id
from config.surfaces import host_matches_surface
from creators import google
from creators.models import Channel, CreatorProfile, MetricSnapshot
from creators.views import (
    VerificationRequired,
    body,
    creator_verified,
    error,
    require_verified_creator,
)

from . import rooms
from .audience import (
    CONSENT_VERSION,
    audience_ready,
    fresh_average_views,
    parse_target,
    replace_audience_slices,
    report_payloads,
    target_cpv,
    target_share_subquery,
)
from .constants import (
    APPLICATION_REVIEW_DAYS,
    MAX_ACTIVE_PITCHES_PER_BUSINESS,
    MAX_APPLICATIONS_PER_DAY,
    MAX_BUSINESS_PROPOSALS_PER_DAY,
    MAX_CAMPAIGNS_PER_BUSINESS,
    MAX_DRAFT_CAMPAIGNS,
    MAX_PITCHES_PER_DAY,
    MAX_REPORTS_PER_DAY,
    PPL_TYPE_ORDER,
    PPL_TYPES,
)
from .discovery import (
    CREATOR_ORDERINGS,
    DIRECTORY_SCAN_LIMIT,
    DISCOVER_SCAN_LIMIT,
    channel_stats,
    company_item,
    company_queryset,
    cpv_order,
    exclude_blocked,
    fee_overlap_q,
    is_open_offer,
    open_offer_q,
    own_pitches,
    parse_discover_params,
    parse_optional_int,
    parse_page,
    parse_ppl_types,
    price_contains_q,
    subscriber_count,
)
from .forms import BusinessForm, CampaignForm, clean_ppl_prices
from .models import (
    Block,
    BusinessAccount,
    Campaign,
    CampaignMessage,
    CampaignReadCursor,
    ChannelAudienceSlice,
    ChatPin,
    CollaborationPrice,
    CollaborationProfile,
    ContactPreference,
    MatchOffer,
    Message,
    Notification,
    OperationLog,
    OperatorAlert,
    QuickPhrase,
    Report,
    Settlement,
)
from .services import (
    ACTIVE_CAMPAIGNS,
    SHARED_FIELDS,
    VISIBLE_OFFERS,
    blocked_between,
    business_reputation,
    business_reputation_map,
    channel_discoverable,
    channel_participating,
    close_dormant_pitch_shell,
    confirm_if_approved,
    cpv,
    creator_reputation,
    creator_reputation_map,
    email_ready,
    log,
    notify,
    participating_channel_ids,
)
from .slack import queue_business_alert
from .validation import clean_amount, clean_fee_range
from .workspace import (
    campaign_next_action,
    campaign_next_action_map,
    current_schedule_plans,
    offer_next_action,
    schedule_state,
)


def surface_api(side, authenticated=True, cache_control="private, no-store"):
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            expected = (
                settings.ADVERTISER_SITE_URL if side == "business" else settings.INFLUENCER_SITE_URL
            )
            if not host_matches_surface(request.get_host(), expected):
                return error("WRONG_SURFACE", 404)
            model = BusinessAccount if side == "business" else CreatorProfile
            if authenticated and (
                not request.user.is_authenticated
                or not model.objects.filter(user=request.user).exists()
            ):
                return error("LOGIN_REQUIRED", 401)
            try:
                response = view(request, *args, **kwargs)
            except ValidationError as exc:
                response = JsonResponse(
                    {"error": "VALIDATION_ERROR", "detail": " ".join(exc.messages),
                     **({"field_errors": exc.message_dict} if hasattr(exc, "message_dict") else {})}, status=400
                )
            except (ValueError, TypeError, json.JSONDecodeError):
                response = error("INVALID_REQUEST")
            except ObjectDoesNotExist:
                response = error("NOT_FOUND", 404)
            except google.ProviderError as exc:
                response = error(exc.code, 400)
            except VerificationRequired:
                response = error("VERIFICATION_REQUIRED", 403)
            except Exception:
                response = error("INTERNAL_ERROR", 503)
            response["Cache-Control"] = cache_control if response.status_code < 400 else "private, no-store"
            return response

        return wrapped

    return decorator


def form_instance(form):
    if not form.is_valid():
        raise ValidationError(
            {field: [str(message) for message in messages] for field, messages in form.errors.items()}
        )
    return form.save(commit=False)


def require_verified_business(user):
    business = BusinessAccount.objects.filter(user=user).first()
    if not business or not business.verified:
        raise VerificationRequired
    return business


def require_console_access(user, side):
    """콘솔 API 호출 자격. 인플루언서는 연결 채널, 광고주는 운영 승인이 필요하다."""
    if side == "creator":
        require_verified_creator(user)
    else:
        require_verified_business(user)


def business_data(business):
    from .logos import logo_url

    return {
        "logo_url": logo_url(business, "business"),
        "name": business.name,
        "website": business.website,
        "pending_website": business.pending_website,
        "representative": business.representative,
        "login_email": business.login_email,
        "contact_phone": business.contact_phone,
        "contact_email": business.contact_email,
        "waitlist_requested_at": business.waitlist_requested_at,
        "status": business.status,
        "status_label": business.get_status_display(),
        "verified": business.verified,
        "review_note": business.review_note,
        "needs_onboarding": business.verified and business.started_at is None,
    }


@surface_api("business", authenticated=False)
@require_GET
@ensure_csrf_cookie
def business_me(request):
    from .business_enrollment import email_is_verified, pending_business

    business = (
        BusinessAccount.objects.filter(user=request.user).first()
        if request.user.is_authenticated
        else None
    )
    preference = ContactPreference.objects.filter(user=request.user).first() if business else None
    pending = pending_business(request) if not request.user.is_authenticated else None
    return JsonResponse(
        {
            "user": {"name": request.user.first_name or "광고주 담당자"} if business else None,
            "analytics_id": (
                current_analytics_id(request.user) if business else None
            ),
            "business": business_data(business) if business else None,
            "pending_enrollment": {
                "email": pending.login_email, "email_verified": email_is_verified(pending),
            } if pending else None,
            "csrf_token": get_token(request),
            "oauth_configured": kakao.configured(),
            "password_auth": True,
            "email_verified": bool(preference and preference.email_verified),
            "needs_password_setup": bool(
                business and not request.user.has_usable_password()
            ),
            "contact": {
                "email": preference.email if preference else "",
                "email_enabled": bool(preference and preference.email_enabled),
                "email_verified": bool(preference and preference.email_verified),
                "email_available": email_ready(),
            },
        }
    )


@surface_api("business")
@require_POST
def business_logout(request):
    capture_event(request, "auth_logged_out")
    logout(request)
    return JsonResponse(
        {"ok": True, "unstamp_url": accounts.stamp_url("business", "remove")}
    )


@surface_api("business")
@require_POST
@sensitive_post_parameters()
@transaction.atomic
def save_business(request):
    """승인된 광고주의 정보 변경. 새 공개 사이트는 운영 검수 전까지 보류한다."""
    require_verified_business(request.user)
    business = BusinessAccount.objects.select_for_update().get(user=request.user)
    previous = (
        business.name,
        business.website,
        business.pending_website,
        business.representative,
        business.contact_phone,
        business.contact_email,
    )
    approved_website = business.website
    business = form_instance(BusinessForm(body(request), instance=business))
    if business.website != approved_website:
        business.pending_website = business.website
        business.website = approved_website
    else:
        business.pending_website = ""
    business.save()
    current = (
        business.name,
        business.website,
        business.pending_website,
        business.representative,
        business.contact_phone,
        business.contact_email,
    )
    if previous != current:
        log(request.user, "광고주 정보 변경", business=business)
    return JsonResponse({"business": business_data(business)})


@surface_api("business")
@require_POST
@sensitive_post_parameters()
@transaction.atomic
def submit_waitlist(request):
    """광고주 확인 신청. 대기 중 수정은 최초 접수 시각과 심사 순서를 유지한다."""
    business = BusinessAccount.objects.select_for_update().get(user=request.user)
    if business.verified:
        raise ValidationError("이미 승인된 광고주입니다. 광고주 정보에서 변경해 주세요.")
    first_request = business.status == "UNVERIFIED"
    resubmitting = business.status != "WAITLIST"
    business = form_instance(BusinessForm(body(request), instance=business))
    business.status = "WAITLIST"
    business.review_note = ""
    business.reviewed_at = None
    business.reviewed_by = None
    if resubmitting:
        business.waitlist_requested_at = timezone.now()
    if not business.consented_at:
        business.consented_at = timezone.now()
    business.save()
    log(request.user, "광고주 확인 신청 접수" if resubmitting else "광고주 확인 신청 정보 수정", business=business)
    if resubmitting:
        capture_event(request, "advertiser_waitlist_submitted")
        queue_business_alert(
            business,
            (
                OperatorAlert.Kind.BUSINESS_WAITLIST
                if first_request
                else OperatorAlert.Kind.BUSINESS_RESUBMITTED
            ),
            business.waitlist_requested_at,
        )
    return JsonResponse(
        {"business": business_data(business)}, status=201 if first_request else 200
    )


@surface_api("business")
@require_POST
@transaction.atomic
def start_business(request):
    require_verified_business(request.user)
    business = BusinessAccount.objects.select_for_update().get(user=request.user)
    if business.started_at is None:
        business.started_at = timezone.now()
        business.save(update_fields=["started_at", "updated_at"])
        capture_event(request, "advertiser_started")
        queue_business_alert(
            business,
            OperatorAlert.Kind.BUSINESS_STARTED,
            business.started_at,
        )
    return JsonResponse({"business": business_data(business)})


def consultation_summary(campaign, user):
    last = campaign.consultation_messages.order_by("-id").first()
    cursor = CampaignReadCursor.objects.filter(campaign=campaign, user=user).first()
    last_read = cursor.last_read_id if cursor else 0
    return {
        "unread": campaign.consultation_messages.filter(id__gt=last_read, side="operator").count(),
        "last_text": last.text[:80] if last else "",
        "last_at": last.created_at if last else None,
        "has_text_message": last is not None,
    }


def consultation_map(campaigns, user):
    """캠페인 목록의 상담 요약을 네 쿼리로 미리 계산한다. 목록 조회 전용이다."""
    campaigns = list(campaigns)
    result = {
        campaign.pk: {"unread": 0, "last_text": "", "last_at": None, "has_text_message": False}
        for campaign in campaigns
    }
    ids = [campaign.pk for campaign in campaigns]
    if not ids:
        return result
    cursor_map = {
        row.campaign_id: row.last_read_id
        for row in CampaignReadCursor.objects.filter(campaign_id__in=ids, user=user)
    }
    last_id_rows = list(
        CampaignMessage.objects.filter(campaign_id__in=ids)
        .values("campaign_id")
        .annotate(last_id=Max("id"))
    )
    last_ids = [row["last_id"] for row in last_id_rows]
    last_messages = (
        {message.pk: message for message in CampaignMessage.objects.filter(pk__in=last_ids)}
        if last_ids
        else {}
    )
    for row in last_id_rows:
        message = last_messages.get(row["last_id"])
        if message:
            result[row["campaign_id"]]["last_text"] = message.text[:80]
            result[row["campaign_id"]]["last_at"] = message.created_at
            result[row["campaign_id"]]["has_text_message"] = True
    floor = min([cursor_map.get(pk, 0) for pk in ids], default=0)
    operator_rows = CampaignMessage.objects.filter(
        campaign_id__in=ids, side="operator", id__gt=floor
    ).values_list("campaign_id", "id")
    for campaign_id, message_id in operator_rows:
        if message_id > cursor_map.get(campaign_id, 0):
            result[campaign_id]["unread"] += 1
    return result


def campaign_data(campaign, user=None, ctx=None):
    ctx = ctx or {}
    consultations = ctx.get("consultation", {})
    next_actions = ctx.get("next_action", {})
    fields = [
        "title",
        "desired_ppl_type",
        "brand",
        "product_url",
        "objective",
        "audience",
        "budget_min",
        "budget_max",
        "schedule",
        "deliverables",
        "rights",
        "revisions",
        "status",
        "mode",
        "published_at",
        "public_note",
        "next_update_at",
        "created_at",
    ]
    return {
        "id": str(campaign.pk),
        **{key: getattr(campaign, key) for key in fields},
        "desired_ppl_type_label": (
            PPL_TYPES[campaign.desired_ppl_type]["label"]
            if campaign.desired_ppl_type
            else None
        ),
        "status_label": campaign.get_status_display(),
        "mode_label": campaign.get_mode_display(),
        "origin": campaign.origin,
        "origin_label": campaign.get_origin_display(),
        "next_action": (
            next_actions[campaign.pk]
            if campaign.pk in next_actions
            else campaign_next_action(campaign)
        ),
        "consultation": (
            None
            if user is None
            else (
                consultations[campaign.pk]
                if campaign.pk in consultations
                else consultation_summary(campaign, user)
            )
        ),
    }


@surface_api("business")
@require_GET
def campaigns(request):
    require_verified_business(request.user)
    rows = list(
        Campaign.objects.filter(business__user=request.user).order_by("-created_at")
    )
    ctx = {
        "consultation": consultation_map(rows, request.user),
        "next_action": campaign_next_action_map(rows),
    }
    return JsonResponse({"campaigns": [campaign_data(c, request.user, ctx) for c in rows]})


@surface_api("business")
@require_POST
@transaction.atomic
def save_campaign(request, campaign_id=None):
    require_verified_business(request.user)
    business = BusinessAccount.objects.select_for_update().get(user=request.user)
    data = body(request)
    campaign = (
        Campaign.objects.select_for_update().get(pk=campaign_id, business=business)
        if campaign_id
        else Campaign(business=business)
    )
    editable = campaign.status in ["DRAFT", "NEEDS_INFO"] or (
        campaign.origin == "PITCH" and campaign.status in ACTIVE_CAMPAIGNS
    )
    if not editable:
        raise ValidationError("초안 또는 조건 보완 요청 상태에서만 수정할 수 있습니다.")
    submit = data.get("submit") is True
    if submit and campaign.origin == "PITCH":
        raise ValidationError("역제안으로 생성된 요청은 저장만 할 수 있습니다.")
    campaign = form_instance(
        CampaignForm(data, instance=campaign, require_complete=submit)
    )
    if campaign_id is None:
        existing = Campaign.objects.filter(business=business, origin=Campaign.Origin.BUSINESS)
        if existing.count() >= MAX_CAMPAIGNS_PER_BUSINESS:
            raise ValidationError("저장 가능한 매칭 요청 수를 초과했습니다. 포투런에 문의해 주세요.")
        if not submit and existing.filter(status=Campaign.Status.DRAFT).count() >= MAX_DRAFT_CAMPAIGNS:
            raise ValidationError(
                f"초안은 최대 {MAX_DRAFT_CAMPAIGNS}개까지 저장할 수 있습니다. "
                "기존 초안을 수정하거나 접수해 주세요."
            )
    for key in ["budget_min", "budget_max", "revisions"]:
        if getattr(campaign, key) is None:
            setattr(campaign, key, Campaign._meta.get_field(key).get_default())
    if submit:
        if not business.verified:
            raise ValidationError("광고주 승인 후 매칭 요청을 접수할 수 있습니다.")
        campaign.status = "RECEIVED"
        if campaign.mode == "DIRECT":
            campaign.published_at = timezone.now()
            campaign.public_note = "캠페인이 인플루언서에게 공개되었습니다. 지원이 도착하면 검토해 주세요."
            campaign.next_update_at = None
        else:
            campaign.public_note = "포투런이 캠페인 조건을 확인합니다. 검토 후 섭외 진행 여부와 다음 안내 시점을 알려드립니다."
    campaign.save()
    log(
        request.user,
        "매칭 요청 접수" if campaign.status == "RECEIVED" else "요청 초안 저장",
        campaign=campaign,
    )
    return JsonResponse(
        {"campaign": campaign_data(campaign, request.user)}, status=201 if not campaign_id else 200
    )


def consultation_message_data(item, user):
    return {
        "id": item.pk,
        "kind": "TEXT",
        "side": item.side,
        "text": item.text,
        "payload": {},
        "mine": item.author_id == user.pk if item.author_id else False,
        "created_at": item.created_at,
    }


@surface_api("business")
@require_GET
def campaign_consultation(request, campaign_id):
    require_verified_business(request.user)
    campaign = Campaign.objects.get(pk=campaign_id, business__user=request.user)
    before = request.GET.get("before")
    after = request.GET.get("after")
    try:
        before_id = int(before) if before else 0
        after_id = int(after) if after else 0
    except ValueError:
        raise ValidationError("메시지 위치를 확인해 주세요.") from None
    query = campaign.consultation_messages
    if before_id:
        messages = list(
            query.filter(id__lt=before_id).order_by("-id")[: rooms.ROOM_PAGE_SIZE]
        )[::-1]
        has_more = bool(
            messages
            and campaign.consultation_messages.filter(id__lt=messages[0].pk).exists()
        )
    elif after_id:
        messages = list(
            query.filter(id__gt=after_id).order_by("id")[: rooms.ROOM_CATCHUP_PAGE_SIZE]
        )
        has_more = False
    else:
        messages = list(query.order_by("-id")[: rooms.ROOM_PAGE_SIZE])[::-1]
        has_more = bool(
            messages
            and campaign.consultation_messages.filter(id__lt=messages[0].pk).exists()
        )
    cursor = CampaignReadCursor.objects.filter(campaign=campaign, user=request.user).first()
    return JsonResponse({
        "messages": [consultation_message_data(item, request.user) for item in messages],
        "has_more": has_more,
        "last_id": campaign.consultation_messages.order_by("-id").values_list("id", flat=True).first() or 0,
        "last_read": cursor.last_read_id if cursor else 0,
        "open": campaign.status not in (Campaign.Status.DRAFT, Campaign.Status.CLOSED, Campaign.Status.COMPLETED),
    })


@surface_api("business")
@require_POST
@transaction.atomic
def campaign_consultation_message(request, campaign_id):
    require_verified_business(request.user)
    campaign = Campaign.objects.select_for_update().get(pk=campaign_id, business__user=request.user)
    if campaign.status in (Campaign.Status.DRAFT, Campaign.Status.CLOSED, Campaign.Status.COMPLETED):
        raise ValidationError("상담 메시지를 남길 수 없는 의뢰입니다.")
    if campaign.mode == "DIRECT":
        raise ValidationError("직접 거래 캠페인은 상담방을 사용하지 않습니다. 협업 목록에서 지원을 검토해 주세요.")
    data = body(request)
    message_text = str(data.get("text", "")).strip()
    client_key = str(data.get("client_key", "")).strip()
    if not message_text or len(message_text) > 3000 or len(client_key) > 64:
        raise ValidationError("메시지는 1~3000자로 입력해 주세요.")
    if client_key:
        existing = campaign.consultation_messages.filter(author=request.user, client_key=client_key).first()
        if existing:
            return JsonResponse({"message": consultation_message_data(existing, request.user)})
    try:
        with transaction.atomic():
            item = CampaignMessage.objects.create(
                campaign=campaign, author=request.user, side="business", text=message_text, client_key=client_key
            )
    except IntegrityError:
        item = campaign.consultation_messages.get(author=request.user, client_key=client_key)
        return JsonResponse({"message": consultation_message_data(item, request.user)})
    log(request.user, "광고주 상담 메시지 접수", campaign=campaign)
    return JsonResponse({"message": consultation_message_data(item, request.user)}, status=201)


@surface_api("business")
@require_POST
@transaction.atomic
def campaign_consultation_read(request, campaign_id):
    require_verified_business(request.user)
    campaign = Campaign.objects.get(pk=campaign_id, business__user=request.user)
    try:
        requested = max(0, int(body(request).get("last_read_id", 0)))
    except (TypeError, ValueError):
        raise ValidationError("읽음 위치를 확인해 주세요.") from None
    last = campaign.consultation_messages.order_by("-id").values_list("id", flat=True).first() or 0
    cursor, _ = CampaignReadCursor.objects.select_for_update().get_or_create(
        campaign=campaign, user=request.user
    )
    cursor.last_read_id = max(cursor.last_read_id, min(requested, last))
    cursor.save(update_fields=["last_read_id", "updated_at"])
    return JsonResponse({"ok": True})


@surface_api("business")
@require_POST
@transaction.atomic
def close_campaign(request, campaign_id):
    require_verified_business(request.user)
    campaign = Campaign.objects.select_for_update().get(pk=campaign_id, business__user=request.user)
    if campaign.status in ["AGREED", "COMPLETED", "CLOSED"]:
        raise ValidationError("조건 확정 이후 종료는 포투런에 협의를 요청해 주세요.")
    pitched = campaign.origin == "PITCH"
    campaign.status = "CLOSED"
    campaign.public_note = (
        "역제안 요청을 종료했습니다." if pitched else "광고주가 요청을 종료했습니다."
    )
    campaign.next_update_at = None
    campaign.published_at = None
    campaign.save()
    for offer in campaign.offers.exclude(status__in=["DECLINED", "EXPIRED", "WITHDRAWN"]):
        offer.status = "WITHDRAWN"
        offer.save()
        notify(
            offer.channel.user,
            "creator",
            "광고주가 역제안 요청을 종료했습니다." if pitched else "광고주가 캠페인 요청을 종료했습니다.",
            target=f"offer:{offer.pk}",
        )
    log(request.user, "광고주 요청 종료", campaign=campaign)
    capture_event(request, "campaign_closed", {"campaign_id": campaign.pk})
    return JsonResponse({"ok": True})


@surface_api("business")
@require_POST
@transaction.atomic
def publish_campaign(request, campaign_id):
    require_verified_business(request.user)
    campaign = Campaign.objects.select_for_update().get(pk=campaign_id, business__user=request.user)
    if campaign.mode != "DIRECT":
        raise ValidationError("직접 거래 캠페인만 공개 상태를 변경할 수 있습니다.")
    if campaign.origin == "PITCH":
        raise ValidationError("역제안으로 생성된 요청은 공개할 수 없습니다.")
    if campaign.status in ["DRAFT", "NEEDS_INFO"]:
        raise ValidationError("의뢰를 접수하면 자동으로 공개됩니다.")
    if campaign.status in ["AGREED", "COMPLETED", "CLOSED"]:
        raise ValidationError("조건 확정 이후에는 공개 상태를 변경할 수 없습니다.")
    publish = body(request).get("publish")
    if publish is True:
        if not campaign.business.verified:
            raise ValidationError("광고주 승인 후 캠페인을 공개할 수 있습니다.")
        campaign.published_at = timezone.now()
        log(request.user, "직접 거래 캠페인 공개", campaign=campaign)
    elif publish is False:
        campaign.published_at = None
        log(request.user, "직접 거래 캠페인 비공개", campaign=campaign)
    else:
        raise ValidationError("공개 여부를 확인해 주세요.")
    campaign.save(update_fields=["published_at"])
    campaign.refresh_from_db()
    if publish is True:
        props = {
            "campaign_id": campaign.pk,
            "budget_min": campaign.budget_min,
            "budget_max": campaign.budget_max,
        }
        if campaign.desired_ppl_type:
            props["desired_ppl_type"] = campaign.desired_ppl_type
        capture_event(request, "campaign_published", props)
    else:
        capture_event(request, "campaign_unpublished", {"campaign_id": campaign.pk})
    return JsonResponse({"campaign": campaign_data(campaign, request.user)})


def creator_base(channel, reputation=None):
    return {
        "channel_id": str(channel.pk),
        "title": channel.metadata.get("title", "채널"),
        "youtube_id": channel.youtube_id,
        **channel_stats(channel),
        "reputation": reputation
        if reputation is not None
        else creator_reputation(channel),
    }


def proposal_item(proposal):
    if not proposal:
        return None
    return {
        "offer_id": str(proposal.pk),
        "status": proposal.status,
        "status_label": proposal.get_status_display(),
        "source": proposal.source,
        "expires_at": proposal.expires_at,
    }


def creator_row(price, proposal=None, reputation=None):
    """광고주 탐색의 1행. 채널이 아니라 채널×PPL 유형이 중복 행으로 뜬다."""
    avg_views = price.profile.channel.avg_views
    return {
        **creator_base(price.profile.channel, reputation),
        "ppl_type": price.ppl_type,
        "ppl_type_label": PPL_TYPES[price.ppl_type]["label"],
        "price": price.amount,
        "avg_views": avg_views,
        "cpv": cpv(price.amount, avg_views),
        "my_proposal": proposal_item(proposal),
    }


def creator_channel_item(channel, proposal=None, reputation=None, allowed_types=None):
    """목록 한 행은 채널 하나이며, 공개된 유형별 가격을 모두 포함한다."""
    prices = sorted(
        channel.collaboration.prices.all(),
        key=lambda item: PPL_TYPE_ORDER.index(item.ppl_type),
    )
    matching = [price for price in prices if not allowed_types or price.ppl_type in allowed_types]
    primary = min(matching, key=lambda price: (price.amount, price.pk)) if matching else None
    share = getattr(channel, "_target_share", None) if audience_ready(channel) else None
    return {
        **creator_base(channel, reputation),
        "avg_views": channel.avg_views,
        "avg_views_at": channel.avg_views_at,
        "target_share": share,
        "primary_ppl_type": primary.ppl_type if primary else None,
        "target_cpv": target_cpv(primary.amount, fresh_average_views(channel), share) if primary else None,
        "prices": [
            {
                "ppl_type": price.ppl_type,
                "ppl_type_label": PPL_TYPES[price.ppl_type]["label"],
                "price": price.amount,
                "cpv": cpv(price.amount, channel.avg_views),
            }
            for price in prices
        ],
        "my_proposal": proposal_item(proposal),
    }


def creator_queryset(user):
    """차단 관계와 본인 채널을 제외한 협업 가능 채널. 유형별 확정가 보유분만 둔다."""
    query = (
        Channel.objects.select_related("collaboration")
        .filter(
            status="CONNECTED",
            collaboration__consented_at__isnull=False,
            collaboration__discovery_paused_at__isnull=True,
            collaboration__prices__isnull=False,
        )
        .exclude(user=user)
        .distinct()
        .order_by("-collaboration__updated_at")
    )
    return exclude_blocked(query, user)


def price_queryset(user):
    """광고주 탐색의 후보 확정가 행. 채널 자격은 디렉터리와 같은 기준이다."""
    query = (
        CollaborationPrice.objects.select_related("profile__channel")
        .filter(
            profile__channel__status="CONNECTED",
            profile__consented_at__isnull=False,
            profile__discovery_paused_at__isnull=True,
        )
        .exclude(profile__channel__user=user)
    )
    return exclude_blocked(query, user, "profile__channel__user_id")


def rank_price_rows(rows, min_subscribers, ordering):
    """구독자 기준은 JSON 메타데이터라 파이썬 단계에서 걸러 정렬한다."""
    ranked = list(rows)
    if min_subscribers is not None:
        ranked = [
            row
            for row in ranked
            if (count := subscriber_count(row.profile.channel.metadata)) is not None
            and count >= min_subscribers
        ]
    if ordering == "subscribers_desc":
        ranked.sort(
            key=lambda row: (
                subscriber_count(row.profile.channel.metadata) is None,
                -(subscriber_count(row.profile.channel.metadata) or 0),
            )
        )
    return ranked


def directory_campaign(user, campaign_id):
    if not campaign_id:
        return None
    try:
        uuid.UUID(str(campaign_id))
    except (ValueError, AttributeError, TypeError):
        raise ValidationError("요청을 확인해 주세요.") from None
    return Campaign.objects.get(pk=campaign_id, business__user=user)


def own_proposals(campaign, channels):
    # 캠페인·채널당 1스레드다. 다시 제안하면 같은 오퍼를 덮어쓰므로
    # 유형별 가격 행이 달라도 채널 단위로 같은 `my_proposal` 뱃지를 공유한다.
    mine = {}
    if campaign is None:
        return mine
    for offer in MatchOffer.objects.filter(
        campaign=campaign, channel__in=channels
    ).order_by("created_at"):
        mine[offer.channel_id] = offer
    return mine


@surface_api("business")
@require_GET
def creator_directory(request):
    from .inquiries import active_q, directory_contacts
    from .models import InquiryThread

    require_verified_business(request.user)
    query = price_queryset(request.user)
    if request.GET.get("channel_id"):
        query = query.filter(profile__channel_id=request.GET["channel_id"])
    keyword = str(request.GET.get("keyword", "")).strip()
    if keyword:
        query = query.filter(profile__channel__metadata__title__icontains=keyword[:120])
    fee_min = parse_optional_int(request.GET.get("fee_min"), "최소 예산")
    fee_max = parse_optional_int(request.GET.get("fee_max"), "최대 예산")
    if fee_min is not None and fee_max is not None and fee_max < fee_min:
        raise ValidationError("최대 예산은 최소 예산 이상으로 입력해 주세요.")
    query = query.filter(price_contains_q("amount", fee_min, fee_max))
    ppl_types = parse_ppl_types(request.GET)
    if ppl_types:
        query = query.filter(ppl_type__in=ppl_types)
    campaign = directory_campaign(request.user, request.GET.get("campaign_id"))
    if str(request.GET.get("hide_contacted", "")).lower() in ["1", "true"]:
        contacted = MatchOffer.objects.filter(
            open_offer_q(), campaign__business__user=request.user
        )
        if campaign is not None:
            contacted = contacted.filter(campaign=campaign)
        query = query.exclude(profile__channel__pk__in=contacted.values("channel_id"))
    ordering = str(request.GET.get("ordering", "") or "updated").strip()
    if ordering not in CREATOR_ORDERINGS | {"target_share_desc", "target_cpv_asc"}:
        raise ValidationError("정렬 조건을 확인해 주세요.")
    ages, gender = parse_target(request.GET)
    if settings.ADVERTISER_AUDIENCE_ENABLED and ages:
        share = target_share_subquery(ages, gender, "profile__channel_id")
        query = query.annotate(_target_share=Case(When(profile__analytics_consent_version=CONSENT_VERSION, profile__analytics_consented_at__isnull=False, then=share), default=None, output_field=FloatField())).annotate(_target_cpv=Case(When(profile__channel__avg_views__gt=0, profile__channel__avg_views_at__gt=timezone.now()-timedelta(days=30), _target_share__gt=0, then=F("amount")*100.0/(F("profile__channel__avg_views")*F("_target_share"))), default=None, output_field=FloatField()))
    if str(request.GET.get("hide_contacted", "")).lower() in ["1", "true"]:
        inquiries = InquiryThread.objects.filter(active_q(), business__user=request.user)
        if campaign:
            inquiries = inquiries.filter(campaign=campaign)
        query = query.exclude(profile__channel_id__in=inquiries.values("channel_id"))
    min_subscribers = parse_optional_int(
        request.GET.get("min_subscribers"), "최소 구독자 수"
    )
    limit, offset = parse_page(request.GET)
    query = query.order_by("-profile__updated_at", "ppl_type", "pk")
    if ordering == "fee_asc":
        query = query.order_by("amount", "-profile__updated_at", "pk")
    elif ordering == "fee_desc":
        query = query.order_by("-amount", "-profile__updated_at", "pk")
    elif ordering == "cpv_asc":
        query = query.order_by(
            cpv_order("amount", "profile__channel__avg_views").asc(nulls_last=True),
            "-profile__updated_at", "pk",
        )
    elif ordering == "cpv_desc":
        query = query.order_by(
            cpv_order("amount", "profile__channel__avg_views").desc(nulls_last=True),
            "-profile__updated_at", "pk",
        )
    if settings.ADVERTISER_AUDIENCE_ENABLED and ages:
        if ordering == "target_share_desc":
            query = query.order_by(F("_target_share").desc(nulls_last=True), "pk")
        elif ordering == "target_cpv_asc":
            query = query.order_by(F("_target_cpv").asc(nulls_last=True), "pk")
    needs_python = min_subscribers is not None or ordering == "subscribers_desc"
    if needs_python:
        # 구독자 기준은 JSON 메타데이터라 파이썬에서 거른다. 전체 스캔을 막도록
        # 후보를 상한까지만 읽는다. 상한을 넘으면 total도 상한 기준으로 센다.
        ranked = rank_price_rows(
            query[:DIRECTORY_SCAN_LIMIT], min_subscribers, ordering
        )
        total = len(ranked)
        page = ranked[offset : offset + limit]
    else:
        total = query.count()
        page = list(query[offset : offset + limit])
    channels = {row.profile.channel.pk: row.profile.channel for row in page}
    mine = own_proposals(campaign, list(channels.values()))
    reputations = creator_reputation_map(list(channels.values()))
    contacts = directory_contacts(request, "business", campaign, channel_ids=list(channels))
    return JsonResponse(
        {
            "creators": [
                {**creator_row(
                    row,
                    mine.get(row.profile.channel.pk),
                    reputations.get(row.profile.channel.pk),
                ), "contact_thread": contacts.get(str(row.profile.channel.pk)), "target_share": getattr(row, "_target_share", None), "target_cpv": getattr(row, "_target_cpv", None)}
                for row in page
            ],
            "analytics_enabled": settings.ADVERTISER_AUDIENCE_ENABLED,
            "total": total,
            "limit": limit,
            "offset": offset,
        }
    )


@surface_api("business")
@require_GET
def creator_channel_directory(request):
    """가격 행의 중복 없이 채널 단위로 정렬·페이지네이션한다."""
    require_verified_business(request.user)
    keyword = str(request.GET.get("keyword", "")).strip()[:120]
    fee_min = parse_optional_int(request.GET.get("fee_min"), "최소 예산")
    fee_max = parse_optional_int(request.GET.get("fee_max"), "최대 예산")
    if fee_min is not None and fee_max is not None and fee_max < fee_min:
        raise ValidationError("최대 예산은 최소 예산 이상으로 입력해 주세요.")
    ppl_types = parse_ppl_types(request.GET)
    target_ages, target_gender = parse_target(request.GET)
    campaign = directory_campaign(request.user, request.GET.get("campaign_id"))
    ordering = str(request.GET.get("ordering", "") or "updated").strip()
    if ordering not in {"updated", "fee_asc", "fee_desc", "cpv_asc", "cpv_desc", "target_share_desc", "target_cpv_asc"}:
        raise ValidationError("정렬 조건을 확인해 주세요.")
    limit, offset = parse_page(request.GET)

    matching_prices = price_queryset(request.user).filter(
        price_contains_q("amount", fee_min, fee_max)
    )
    if ppl_types:
        matching_prices = matching_prices.filter(ppl_type__in=ppl_types)
    cheapest_price = matching_prices.filter(
        profile__channel_id=OuterRef("pk")
    ).order_by("amount", "pk").values("amount")[:1]
    query = creator_queryset(request.user).filter(
        pk__in=matching_prices.values("profile__channel_id")
    )
    if keyword:
        query = query.filter(metadata__title__icontains=keyword)
    if str(request.GET.get("hide_contacted", "")).lower() in {"1", "true"}:
        contacted = MatchOffer.objects.filter(
            open_offer_q(), campaign__business__user=request.user
        )
        if campaign is not None:
            contacted = contacted.filter(campaign=campaign)
        query = query.exclude(pk__in=contacted.values("channel_id"))
    query = query.annotate(
        _sort_fee=Subquery(cheapest_price),
        _sort_cpv=Case(
            When(avg_views__gt=0, then=F("_sort_fee") * 1.0 / F("avg_views")),
            default=None,
            output_field=FloatField(),
        ),
    )
    if settings.ADVERTISER_AUDIENCE_ENABLED and target_ages:
        share_query = target_share_subquery(target_ages, target_gender)
        query = query.annotate(_target_share=Case(
            When(collaboration__analytics_consent_version=CONSENT_VERSION, collaboration__analytics_consented_at__isnull=False, then=share_query),
            default=None, output_field=FloatField(),
        )).annotate(_sort_target_cpv=Case(
            When(avg_views__gt=0, avg_views_at__gt=timezone.now() - timedelta(days=30), _target_share__gt=0, then=F("_sort_fee") * 100.0 / (F("avg_views") * F("_target_share"))),
            default=None, output_field=FloatField(),
        ))
    if ordering == "fee_asc":
        query = query.order_by("_sort_fee", "pk")
    elif ordering == "fee_desc":
        query = query.order_by("-_sort_fee", "pk")
    elif ordering == "cpv_asc":
        query = query.order_by(F("_sort_cpv").asc(nulls_last=True), "pk")
    elif ordering == "cpv_desc":
        query = query.order_by(F("_sort_cpv").desc(nulls_last=True), "pk")
    elif ordering == "target_share_desc" and settings.ADVERTISER_AUDIENCE_ENABLED and target_ages:
        query = query.order_by(F("_target_share").desc(nulls_last=True), "pk")
    elif ordering == "target_cpv_asc" and settings.ADVERTISER_AUDIENCE_ENABLED and target_ages:
        query = query.order_by(F("_sort_target_cpv").asc(nulls_last=True), "pk")
    else:
        query = query.order_by("-collaboration__updated_at", "pk")
    total = query.count()
    page = list(
        query.select_related("collaboration")
        .prefetch_related("collaboration__prices")[offset : offset + limit]
    )
    mine = own_proposals(campaign, page)
    reputations = creator_reputation_map(page)
    return JsonResponse({
        "creators": [
            creator_channel_item(channel, mine.get(channel.pk), reputations.get(channel.pk), ppl_types)
            for channel in page
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
        "analytics_enabled": settings.ADVERTISER_AUDIENCE_ENABLED,
    })


@surface_api("business")
@require_GET
def creator_directory_detail(request, channel_id):
    require_verified_business(request.user)
    target_ages, target_gender = parse_target(request.GET)
    try:
        channel = creator_queryset(request.user).get(pk=channel_id)
    except (Channel.DoesNotExist, ValueError):
        raise Channel.DoesNotExist from None
    campaign = directory_campaign(request.user, request.GET.get("campaign_id"))
    mine = own_proposals(campaign, [channel])
    prices = sorted(
        channel.collaboration.prices.all(),
        key=lambda item: PPL_TYPE_ORDER.index(item.ppl_type),
    )
    avg = channel.avg_views
    share = None
    if audience_ready(channel) and target_ages:
        slices = ChannelAudienceSlice.objects.filter(
            channel=channel, age_group__in=target_ages,
            collected_at__gt=timezone.now() - timedelta(days=30),
        )
        if target_gender != "all":
            slices = slices.filter(gender=target_gender)
        share = slices.aggregate(total=Sum("percentage"))["total"]
    reports = report_payloads(channel)
    return JsonResponse(
        {
            "creator": {
                **creator_base(channel),
                "avg_views": avg,
                "avg_views_at": channel.avg_views_at,
                "target_share": share,
                "reports": reports,
                "videos": [
                    {"title": video.metadata.get("title", "영상"), "youtube_id": video.youtube_id,
                     "view_count": video.metadata.get("view_count"), "published_at": video.metadata.get("published_at")}
                    for video in channel.videos.order_by("-metadata__published_at")[:8]
                ],
                "prices": [
                    {
                        "ppl_type": item.ppl_type,
                        "ppl_type_label": PPL_TYPES[item.ppl_type]["label"],
                        "price": item.amount,
                        "cpv": cpv(item.amount, avg),
                        "target_cpv": target_cpv(item.amount, fresh_average_views(channel), share),
                    }
                    for item in prices
                ],
                "my_proposal": proposal_item(mine.get(channel.pk)),
            }
        }
    )


@surface_api("business")
@require_POST
@transaction.atomic
def propose_creator(request):
    require_verified_business(request.user)
    business = BusinessAccount.objects.select_for_update().get(user=request.user)
    data = body(request)
    try:
        campaign_id = uuid.UUID(str(data.get("campaign_id", "")))
        channel_id = uuid.UUID(str(data.get("channel_id", "")))
    except (ValueError, AttributeError, TypeError):
        raise ValidationError("제안할 캠페인과 인플루언서를 선택해 주세요.") from None
    campaign = Campaign.objects.select_for_update().get(pk=campaign_id, business=business)
    if campaign.origin == "PITCH":
        raise ValidationError("역제안 전용 요청으로 다른 인플루언서에게 제안할 수 없습니다.")
    if campaign.mode != "DIRECT":
        raise ValidationError("직접 거래 캠페인에서만 인플루언서에게 제안할 수 있습니다.")
    if campaign.status not in ACTIVE_CAMPAIGNS:
        raise ValidationError("진행 중인 캠페인에만 제안할 수 있습니다.")
    channel = Channel.objects.select_for_update().get(pk=channel_id)
    if channel.user_id == request.user.pk:
        raise ValidationError("본인 채널에는 제안할 수 없습니다.")
    if blocked_between(request.user.pk, channel.user_id):
        raise ValidationError("차단 관계인 인플루언서에게는 제안할 수 없습니다.")
    if not channel_discoverable(channel):
        raise ValidationError("협업에 참여 중인 채널에만 제안할 수 있습니다.")
    fee_min, fee_max = clean_fee_range(data, "proposed_fee", "제안 보수")
    ppl_type = clean_optional_ppl_type(data)
    note = str(data.get("business_note", "")).strip()
    if not note or len(note) > 5000:
        raise ValidationError("제안 메시지를 1~5000자로 입력해 주세요.")
    day_ago = timezone.now() - timedelta(days=1)
    if (
        OperationLog.objects.filter(
            actor=request.user, action="광고주 직접 제안 발송", created_at__gt=day_ago
        ).count()
        >= MAX_BUSINESS_PROPOSALS_PER_DAY
    ):
        raise ValidationError("오늘 제안 가능한 횟수를 초과했습니다.")
    existing = MatchOffer.objects.select_for_update().filter(
        campaign=campaign, channel=channel
    ).first()
    if existing and is_open_offer(existing):
        raise ValidationError("이미 지원·협의 중인 인플루언서입니다.")
    expires_at = timezone.now() + timedelta(days=APPLICATION_REVIEW_DAYS)
    if existing:
        existing.status = "SENT"
        existing.source = "BUSINESS_SOURCED"
        existing.proposed_fee_min, existing.proposed_fee_max = fee_min, fee_max
        existing.ppl_type = ppl_type
        existing.business_note = note
        existing.creator_fee = None
        existing.idea = ""
        existing.available_schedule = ""
        existing.operator_note = ""
        existing.shared_fields = []
        existing.share_consented_at = None
        existing.business_contact_consent = existing.creator_contact_consent = False
        existing.business_approved_version = existing.creator_approved_version = 0
        existing.final_terms = ""
        existing.expires_at = expires_at
        existing.save()
        offer = existing
    else:
        try:
            with transaction.atomic():
                offer = MatchOffer.objects.create(
                    campaign=campaign,
                    channel=channel,
                    status="SENT",
                    source="BUSINESS_SOURCED",
                    proposed_fee_min=fee_min,
                    proposed_fee_max=fee_max,
                    ppl_type=ppl_type,
                    business_note=note,
                    expires_at=expires_at,
                )
        except IntegrityError:
            raise ValidationError("이미 지원·협의 중인 인플루언서입니다.") from None
    notify(
        channel.user,
        "creator",
        "광고주가 직접 보낸 캠페인 제안이 도착했습니다. 조건을 확인하고 응답해 주세요.",
        target=f"offer:{offer.pk}",
    )
    log(request.user, "광고주 직접 제안 발송", campaign=campaign)
    capture_event(request, "offer_created", created_offer_props(offer, campaign))
    return JsonResponse({"offer": offer_data(offer, "business", request.user)}, status=201)


def market_item(campaign, mine, reputations, ctx=None):
    from .logos import logo_url

    application = mine.get(campaign.pk)
    return {
        **campaign_data(campaign, None, ctx),
        "company_id": campaign.business_id,
        "company_name": campaign.business.name,
        "company_logo_url": logo_url(campaign.business),
        "company_website": campaign.business.website,
        "company_verification": campaign.business.get_status_display(),
        "company_reputation": reputations.get(campaign.business_id),
        "my_application": (
            {
                "offer_id": str(application.pk),
                "channel_id": str(application.channel_id),
                "status": application.status,
                "status_label": application.get_status_display(),
                "expires_at": application.expires_at,
            }
            if application
            else None
        ),
    }


def market_queryset(user):
    """차단 관계와 본인 광고주를 제외한 공개 직접 거래 캠페인."""
    query = (
        Campaign.objects.select_related("business", "business__logo").defer("business__logo__content")
        .filter(
            mode="DIRECT",
            published_at__isnull=False,
            status__in=ACTIVE_CAMPAIGNS,
            business__status="REVIEW_APPROVED",
        )
        .exclude(business__user=user)
        .order_by("-published_at")
    )
    return exclude_blocked(query, user, "business__user_id")


def own_applications(user, campaigns):
    mine = {}
    for offer in MatchOffer.objects.filter(
        channel__user=user, campaign__in=campaigns
    ).order_by("created_at"):
        mine[offer.campaign_id] = offer
    return mine


def filtered_market_queryset(user, spec):
    """통합 피드의 캠페인 후보. 공개 직접 거래만 같은 조건으로 건다."""
    query = market_queryset(user)
    if spec["keyword"]:
        query = query.filter(
            Q(title__icontains=spec["keyword"])
            | Q(brand__icontains=spec["keyword"])
            | Q(business__name__icontains=spec["keyword"])
        )
    query = query.filter(
        fee_overlap_q(
            "budget_min", "budget_max", spec["budget_min"], spec["budget_max"], open_max=False
        )
    )
    if spec["ppl_types"]:
        # 희망 유형 미지정(레거시·미정)은 모든 유형 조건에 둔다. 숨기면 기존 캠페인이 필터에서 증발한다.
        query = query.filter(
            Q(desired_ppl_type__in=spec["ppl_types"]) | Q(desired_ppl_type__isnull=True)
        )
    if spec["hide_contacted"]:
        applied = MatchOffer.objects.filter(
            open_offer_q(), channel__user=user
        ).values("campaign_id")
        query = query.exclude(pk__in=applied)
    return query


def open_company_campaign_q():
    """광고주 매칭에 쓰는 공개 캠페인 조건. 시장 목록·광고주 카드와 같은 기준이다."""
    return Q(
        campaigns__mode="DIRECT",
        campaigns__published_at__isnull=False,
        campaigns__status__in=ACTIVE_CAMPAIGNS,
    )


def filtered_company_queryset(user, spec):
    """통합 피드의 광고주 후보. 조건마다 해당 캠페인을 보유했는지 따진다."""
    query = company_queryset(user)
    campaign_match = open_company_campaign_q()
    has_campaign_filter = bool(spec["ppl_types"]) or spec["budget_min"] is not None or spec["budget_max"] is not None
    if spec["budget_max"] is not None:
        campaign_match &= Q(campaigns__budget_min__lte=spec["budget_max"])
    if spec["budget_min"] is not None:
        campaign_match &= Q(campaigns__budget_max__gte=spec["budget_min"])
    if spec["ppl_types"]:
        campaign_match &= (
            Q(campaigns__desired_ppl_type__in=spec["ppl_types"])
            | Q(campaigns__desired_ppl_type__isnull=True)
        )
    if has_campaign_filter:
        # 같은 공개 캠페인이 예산과 유형 조건을 모두 만족해야 한다.
        query = query.filter(campaign_match)
    if spec["keyword"]:
        query = query.filter(name__icontains=spec["keyword"])
    if spec["hide_contacted"]:
        pitched = MatchOffer.objects.filter(
            open_offer_q(),
            channel__user=user,
            source="CREATOR_PITCHED",
        ).values("campaign__business_id")
        query = query.exclude(pk__in=pitched)
    return query.distinct()


def discover_sort_key(kind, row, ordering):
    moment = row["published_at"] if kind == "campaign" else (
        row["_last_published"] or row["updated_at"]
    )
    recent = -moment.timestamp() if moment else 0
    budget = row["budget_max"] if kind == "campaign" else row["_budget_max"]
    if ordering == "budget_desc":
        return (-(budget if budget is not None else -1), recent, kind, str(row["id"]))
    return (recent, -(budget if budget is not None else -1), kind, str(row["id"]))


@surface_api("creator")
@require_GET
def discover_feed(request):
    """캠페인과 광고주를 한 목록으로 섞어 보여주는 통합 탐색 피드."""
    require_verified_creator(request.user)
    from .inquiries import active_q, directory_contacts
    from .models import InquiryThread

    spec = parse_discover_params(request.GET)
    kind = request.GET.get("kind", "all")
    if kind not in {"all", "campaign", "company"}:
        raise ValidationError("탐색 종류를 확인해 주세요.")
    campaigns = filtered_market_queryset(request.user, spec)
    companies = filtered_company_queryset(request.user, spec)
    if request.GET.get("campaign_id"):
        campaigns = campaigns.filter(pk=request.GET["campaign_id"])
    if request.GET.get("company_id"):
        company = company_queryset(request.user).get(pk=request.GET["company_id"])
        campaigns = campaigns.filter(business=company)
    if spec["hide_contacted"]:
        contacted = InquiryThread.objects.filter(active_q(), channel__user=request.user)
        campaigns = campaigns.exclude(pk__in=contacted.values("campaign_id"))
        companies = companies.exclude(pk__in=contacted.values("business_id"))
    if kind == "campaign":
        campaigns = campaigns.order_by("-budget_max", "-published_at", "pk") if spec["ordering"] == "budget_desc" else campaigns.order_by("-published_at", "pk")
        total = campaigns.count()
        page = list(campaigns[spec["offset"]:spec["offset"]+spec["limit"]])
        contacts = directory_contacts(request, "creator", campaign_ids=[item.pk for item in page])
        mine = own_applications(request.user, page)
        reputations = business_reputation_map([item.business for item in page])
        ctx = {"next_action": campaign_next_action_map(page)}
        return JsonResponse({"items": [{"kind": "campaign", "campaign": {**market_item(item, mine, reputations, ctx), "contact_thread": contacts.get(str(item.pk))}} for item in page], "total": total, "limit": spec["limit"], "offset": spec["offset"]})
    if kind == "company":
        campaigns = campaigns.none()
    # 두 종류를 섞어 정렬하므로 후보를 상한까지만 읽는다. 상한을 넘으면
    # total도 상한 기준으로 센다. 키셋 페이지네이션 전환 시 함께 정리한다.
    camp_rows = [
        {"kind": "campaign", "id": row["id"], **row}
        for row in campaigns.values("id", "published_at", "budget_max")[
            :DISCOVER_SCAN_LIMIT
        ]
    ]
    comp_rows = [
        {"kind": "company", "id": row["id"], **row}
        for row in companies.annotate(
            _last_published=Max("campaigns__published_at", filter=open_company_campaign_q()),
            _budget_max=Max(
                "campaigns__budget_max",
                filter=Q(
                    campaigns__mode="DIRECT",
                    campaigns__published_at__isnull=False,
                    campaigns__status__in=ACTIVE_CAMPAIGNS,
                ),
            ),
        ).values("id", "_last_published", "_budget_max", "updated_at")[
            :DISCOVER_SCAN_LIMIT
        ]
    ]
    ranked = sorted(
        camp_rows + comp_rows,
        key=lambda row: discover_sort_key(row["kind"], row, spec["ordering"]),
    )
    total = len(ranked)
    page = ranked[spec["offset"] : spec["offset"] + spec["limit"]]
    camp_map = {
        campaign.pk: campaign
        for campaign in Campaign.objects.select_related("business", "business__logo").defer("business__logo__content").filter(
            pk__in=[row["id"] for row in page if row["kind"] == "campaign"]
        )
    }
    bus_ids = [row["id"] for row in page if row["kind"] == "company"]
    bus_map = {
        business.pk: business
        for business in BusinessAccount.objects.select_related("logo").defer("logo__content").filter(pk__in=bus_ids)
    }
    page_campaigns = [camp_map[row["id"]] for row in page if row["kind"] == "campaign"]
    page_businesses = [bus_map[row["id"]] for row in page if row["kind"] == "company"]
    mine = own_applications(request.user, page_campaigns)
    reputation_businesses = list(
        {
            business.pk: business
            for business in [campaign.business for campaign in page_campaigns]
            + page_businesses
        }.values()
    )
    reputations = business_reputation_map(reputation_businesses)
    campaign_ctx = {"next_action": campaign_next_action_map(page_campaigns)}
    campaigns_map = company_campaigns_map(page_businesses)
    pitches = own_pitches(request.user, page_businesses)
    items = []
    for row in page:
        if row["kind"] == "campaign":
            campaign = camp_map[row["id"]]
            items.append(
                {
                    "kind": "campaign",
                    "campaign": market_item(campaign, mine, reputations, campaign_ctx),
                }
            )
        else:
            business = bus_map[row["id"]]
            items.append(
                {
                    "kind": "company",
                    "company": company_item(
                        business,
                        campaigns_map.get(business.pk, []),
                        pitches.get(business.pk),
                        reputations.get(business.pk),
                    ),
                }
            )
    return JsonResponse(
        {"items": items, "total": total, "limit": spec["limit"], "offset": spec["offset"]}
    )


@surface_api("creator")
@require_GET
def company_list(request):
    """광고주 한 곳을 한 행으로 반환한다. 캠페인은 목록 안에서 펼친다."""
    from .inquiries import active_q, directory_contacts
    from .models import InquiryThread

    require_verified_creator(request.user)
    spec = parse_discover_params(request.GET)
    matching_campaigns = market_queryset(request.user).filter(
        business_id=OuterRef("pk")
    )
    if spec["budget_max"] is not None:
        matching_campaigns = matching_campaigns.filter(
            budget_min__lte=spec["budget_max"]
        )
    if spec["budget_min"] is not None:
        matching_campaigns = matching_campaigns.filter(
            budget_max__gte=spec["budget_min"]
        )
    if spec["ppl_types"]:
        matching_campaigns = matching_campaigns.filter(
            Q(desired_ppl_type__in=spec["ppl_types"])
            | Q(desired_ppl_type__isnull=True)
        )
    query = company_queryset(request.user)
    if request.GET.get("company_id"):
        query = query.filter(pk=request.GET["company_id"])
    if spec["ppl_types"] or spec["budget_min"] is not None or spec["budget_max"] is not None:
        query = query.filter(Exists(matching_campaigns))
    if spec["keyword"]:
        keyword = spec["keyword"]
        query = query.filter(
            Q(name__icontains=keyword)
            | Exists(
                matching_campaigns.filter(
                    Q(title__icontains=keyword) | Q(brand__icontains=keyword)
                )
            )
        )
    if spec["hide_contacted"]:
        contacted = MatchOffer.objects.filter(
            open_offer_q(), channel__user=request.user
        ).values("campaign__business_id")
        query = query.exclude(pk__in=contacted).exclude(pk__in=InquiryThread.objects.filter(active_q(), channel__user=request.user).values("business_id"))
    total = query.count()
    query = query.annotate(
        _last_published=Max("campaigns__published_at", filter=open_company_campaign_q()),
        _budget_max=Max("campaigns__budget_max", filter=open_company_campaign_q()),
    )
    if spec["ordering"] == "budget_desc":
        query = query.order_by(
            F("_budget_max").desc(nulls_last=True),
            F("_last_published").desc(nulls_last=True), "pk",
        )
    else:
        query = query.order_by(
            F("_last_published").desc(nulls_last=True), "-updated_at", "pk"
        )
    page = list(query[spec["offset"] : spec["offset"] + spec["limit"]])
    live = list(
        market_queryset(request.user)
        .filter(business__in=page)
        .order_by("-published_at", "pk")
    )
    matching_ids = set(
        filtered_market_queryset(request.user, spec)
        .filter(business__in=page)
        .values_list("pk", flat=True)
    )
    campaigns_by_company = {}
    previews_by_company = {}
    for campaign in live:
        campaigns_by_company.setdefault(campaign.business_id, []).append(campaign)
        preview = previews_by_company.setdefault(campaign.business_id, [])
        if campaign.pk in matching_ids and len(preview) < 2:
            preview.append(campaign)
    preview_campaigns = [
        campaign for rows in previews_by_company.values() for campaign in rows
    ]
    mine = own_applications(request.user, preview_campaigns)
    reputations = business_reputation_map(page)
    pitches = own_pitches(request.user, page)
    campaign_ctx = {"next_action": campaign_next_action_map(preview_campaigns)}
    contacts = directory_contacts(request, "creator", business_ids=[item.pk for item in page])
    companies = []
    for business in page:
        all_live = campaigns_by_company.get(business.pk, [])
        item = company_item(
            business, all_live, pitches.get(business.pk), reputations.get(business.pk)
        )
        item["contact_thread"] = contacts.get(f"company:{business.pk}")
        item["open_campaign_count"] = len(all_live)
        item["matching_campaign_count"] = sum(
            campaign.pk in matching_ids for campaign in all_live
        )
        item["open_campaigns"] = [
            market_item(campaign, mine, reputations, campaign_ctx)
            for campaign in previews_by_company.get(business.pk, [])
        ]
        companies.append(item)
    return JsonResponse({
        "companies": companies,
        "total": total,
        "limit": spec["limit"],
        "offset": spec["offset"],
    })


@surface_api("creator")
@require_GET
def company_campaign_list(request, business_id):
    """같은 목록 안에서 펼칠 공개 캠페인을 누락 없이 페이지로 제공한다."""
    require_verified_creator(request.user)
    business = company_queryset(request.user).get(pk=business_id)
    limit, offset = parse_page(request.GET)
    query = market_queryset(request.user).filter(business=business).order_by(
        "-published_at", "pk"
    )
    total = query.count()
    page = list(query[offset : offset + limit])
    mine = own_applications(request.user, page)
    reputations = {business.pk: business_reputation(business)}
    ctx = {"next_action": campaign_next_action_map(page)}
    return JsonResponse({
        "campaigns": [market_item(campaign, mine, reputations, ctx) for campaign in page],
        "total": total,
        "limit": limit,
        "offset": offset,
    })


@surface_api("creator")
@require_GET
def market_campaign_detail(request, campaign_id):
    require_verified_creator(request.user)
    try:
        campaign = market_queryset(request.user).get(pk=campaign_id)
    except (Campaign.DoesNotExist, ValueError):
        raise Campaign.DoesNotExist from None
    mine = own_applications(request.user, [campaign])
    reputations = {campaign.business_id: business_reputation(campaign.business)}
    return JsonResponse({"campaign": market_item(campaign, mine, reputations)})


def company_campaigns_map(businesses):
    grouped = {}
    for campaign in Campaign.objects.filter(business__in=businesses).order_by(
        "-published_at", "-created_at"
    ):
        grouped.setdefault(campaign.business_id, []).append(campaign)
    return grouped


@surface_api("creator")
@require_GET
def company_directory_detail(request, business_id):
    require_verified_creator(request.user)
    try:
        business = company_queryset(request.user).get(pk=business_id)
    except (BusinessAccount.DoesNotExist, ValueError):
        raise BusinessAccount.DoesNotExist from None
    campaigns_map = company_campaigns_map([business])
    pitches = own_pitches(request.user, [business])
    return JsonResponse(
        {
            "company": company_item(
                business, campaigns_map.get(business.pk, []), pitches.get(business.pk)
            )
        }
    )


@surface_api("creator")
@require_POST
@transaction.atomic
def pitch_company(request, business_id):
    """광고주에 역제안 PPL을 보낸다. 광고주 명의 쉘 캠페인+오퍼를 만들어 채팅으로 잇는다."""
    require_verified_creator(request.user)
    CreatorProfile.objects.select_for_update().get(user=request.user)
    business = BusinessAccount.objects.select_for_update().get(
        pk=business_id, status=BusinessAccount.Status.REVIEW_APPROVED
    )
    if business.user_id == request.user.pk:
        raise ValidationError("본인 광고주에는 역제안할 수 없습니다.")
    if blocked_between(request.user.pk, business.user_id):
        raise ValidationError("차단 관계인 광고주에는 역제안할 수 없습니다.")
    data = body(request)
    try:
        channel_id = uuid.UUID(str(data.get("channel_id", "")))
    except (ValueError, AttributeError, TypeError):
        raise ValidationError("역제안할 채널을 선택해 주세요.") from None
    channel = Channel.objects.select_for_update().get(pk=channel_id, user=request.user)
    if channel.status != "CONNECTED" or not channel_participating(channel):
        raise ValidationError("연결된 채널의 매칭 참여 조건을 먼저 저장해 주세요.")
    client_key = str(data.get("client_key", "")).strip()
    if not client_key or len(client_key) > 64:
        raise ValidationError("잘못된 요청입니다.")
    existing_key = MatchOffer.objects.filter(
        channel=channel, client_key=client_key
    ).first()
    if existing_key:
        if existing_key.campaign.business_id != business.pk or existing_key.source != "CREATOR_PITCHED":
            raise ValidationError("다른 역제안에서 이미 사용한 중복 방지 키입니다.")
        return JsonResponse(
            {
                "offer": offer_data(existing_key, "creator", request.user),
                "campaign": campaign_data(existing_key.campaign, request.user),
            }
        )
    if MatchOffer.objects.filter(
        open_offer_q(),
        channel__user=request.user,
        campaign__business=business,
        source="CREATOR_PITCHED",
    ).exists():
        raise ValidationError("이미 검토 중인 역제안이 있습니다. 광고주 응답을 기다리거나 기존 제안을 철회해 주세요.")
    day_ago = timezone.now() - timedelta(days=1)
    if (
        OperationLog.objects.filter(
            actor=request.user, action="인플루언서 역제안 접수", created_at__gt=day_ago
        ).count()
        >= MAX_PITCHES_PER_DAY
    ):
        raise ValidationError("오늘 역제안 가능한 횟수를 초과했습니다.")
    fee, ppl_type, idea, schedule, fields = clean_application_pitch(data)
    if Campaign.objects.filter(business=business, origin="PITCH", status__in=ACTIVE_CAMPAIGNS).count() >= MAX_ACTIVE_PITCHES_PER_BUSINESS:
        raise ValidationError("광고주가 검토 중인 역제안이 많습니다. 진행 중인 검토가 끝난 뒤 다시 제안해 주세요.")
    channel_title = channel.metadata.get("title", "채널")
    try:
        with transaction.atomic():
            campaign = Campaign.objects.create(
                business=business,
                origin=Campaign.Origin.PITCH,
                mode=Campaign.Mode.DIRECT,
                status=Campaign.Status.RECEIVED,
                title=f"역제안 · {channel_title}"[:120],
                brand=business.name,
                objective="인플루언서 역제안 접수",
                audience="상관 없음",
                budget_min=fee,
                budget_max=fee,
                schedule=schedule,
                deliverables=idea,
                rights="2차 활용: 협의 · 경쟁사 제한: 없음",
                revisions=1,
                public_note="인플루언서 역제안으로 생성된 요청입니다. 조건을 보완하고 채팅에서 협의해 주세요.",
            )
            offer = MatchOffer.objects.create(
                campaign=campaign,
                channel=channel,
                status="APPLIED",
                source="CREATOR_PITCHED",
                creator_fee=fee,
                ppl_type=ppl_type,
                idea=idea,
                available_schedule=schedule,
                shared_fields=fields,
                share_consented_at=timezone.now(),
                client_key=client_key,
                expires_at=timezone.now() + timedelta(days=APPLICATION_REVIEW_DAYS),
            )
    except IntegrityError:
        # 같은 키의 동시 전송이 먼저 확정됐다. 쉘과 오퍼는 함께 롤백됐으니 기존 역제안을 돌려준다.
        offer = MatchOffer.objects.get(channel=channel, client_key=client_key)
        return JsonResponse(
            {
                "offer": offer_data(offer, "creator", request.user),
                "campaign": campaign_data(offer.campaign, request.user),
            }
        )
    notify(
        business.user,
        "business",
        "새 역제안이 도착했습니다. 지원 내용과 채팅을 확인해 주세요.",
        target=f"offer:{offer.pk}",
    )
    log(request.user, "인플루언서 역제안 접수", campaign=campaign)
    capture_event(request, "offer_created", created_offer_props(offer, campaign))
    return JsonResponse(
        {
            "offer": offer_data(offer, "creator", request.user),
            "campaign": campaign_data(campaign, request.user),
        },
        status=201,
    )


def clean_exact_fee(data, label):
    return clean_amount(data.get("creator_fee"), f"{label} 확정가")


def clean_ppl_type(data):
    """지원·응답의 PPL 유형을 검증한다."""
    code = str(data.get("ppl_type", "")).strip()
    if code not in PPL_TYPES:
        raise ValidationError("PPL 유형을 선택해 주세요.") from None
    return code


def clean_optional_ppl_type(data):
    """광고주 제안의 진입 유형 참조를 검증한다. 비어 있으면 None이다."""
    code = str(data.get("ppl_type", "") or "").strip()
    if not code:
        return None
    if code not in PPL_TYPES:
        raise ValidationError("PPL 유형을 확인해 주세요.") from None
    return code


def created_offer_props(offer, campaign):
    """`offer_created` 속성. 유형 참조가 있을 때만 `ppl_type`을 싣는다."""
    props = {
        "source": offer.source,
        "campaign_id": campaign.pk,
        "offer_id": offer.pk,
    }
    if offer.ppl_type:
        props["ppl_type"] = offer.ppl_type
    return props


def clean_application_pitch(data):
    """지원·지원 수정의 보수·유형·아이디어·일정·공유 항목을 검증한다."""
    fee = clean_exact_fee(data, "희망 보수")
    ppl_type = clean_ppl_type(data)
    idea = str(data.get("idea", "")).strip()
    schedule = str(data.get("available_schedule", "")).strip()
    fields = data.get("shared_fields", [])
    if (
        not idea
        or len(idea) > 5000
        or not schedule
        or len(schedule) > 300
        or not isinstance(fields, list)
        or not set(fields).issubset(SHARED_FIELDS)
    ):
        raise ValidationError(
            "희망 보수·유형·아이디어·일정과 올바른 공유 항목을 입력해 주세요."
        )
    return fee, ppl_type, idea, schedule, fields


@surface_api("creator")
@require_POST
@transaction.atomic
def apply_campaign(request, campaign_id):
    require_verified_creator(request.user)
    # 여러 채널·캠페인에 동시에 지원해도 사용자별 상한을 공유한다.
    CreatorProfile.objects.select_for_update().get(user=request.user)
    campaign = (
        Campaign.objects.select_for_update()
        .select_related("business")
        .filter(mode="DIRECT", published_at__isnull=False, status__in=ACTIVE_CAMPAIGNS)
        .get(pk=campaign_id)
    )
    if campaign.business.user_id == request.user.pk:
        raise ValidationError("본인 광고주의 캠페인에는 지원할 수 없습니다.")
    if not campaign.business.verified:
        raise ValidationError("광고주 승인을 다시 확인하고 있습니다. 확인 후 지원할 수 있습니다.")
    if blocked_between(request.user.pk, campaign.business.user_id):
        raise ValidationError("차단 관계인 캠페인은 지원할 수 없습니다.")
    data = body(request)
    try:
        channel_id = uuid.UUID(str(data.get("channel_id", "")))
    except (ValueError, AttributeError, TypeError):
        raise ValidationError("지원할 채널을 선택해 주세요.") from None
    channel = Channel.objects.select_for_update().get(pk=channel_id, user=request.user)
    if channel.status != "CONNECTED" or not channel_participating(channel):
        raise ValidationError("연결된 채널의 매칭 참여 조건을 먼저 저장해 주세요.")
    day_ago = timezone.now() - timedelta(days=1)
    if (
        OperationLog.objects.filter(
            actor=request.user, action="인플루언서 캠페인 지원", created_at__gt=day_ago
        ).count()
        >= MAX_APPLICATIONS_PER_DAY
    ):
        raise ValidationError("오늘 지원 가능한 횟수를 초과했습니다.")
    fee, ppl_type, idea, schedule, fields = clean_application_pitch(data)
    existing = MatchOffer.objects.select_for_update().filter(
        campaign=campaign, channel=channel
    ).first()
    if existing and is_open_offer(existing):
        raise ValidationError("이미 지원했거나 협의 중인 캠페인입니다.")
    expires_at = timezone.now() + timedelta(days=APPLICATION_REVIEW_DAYS)
    if existing:
        existing.status = "APPLIED"
        existing.source = "CREATOR_APPLIED"
        existing.proposed_fee_min, existing.proposed_fee_max = 0, 0
        existing.creator_fee = fee
        existing.ppl_type = ppl_type
        existing.idea, existing.available_schedule = idea, schedule
        existing.shared_fields = fields
        existing.share_consented_at = timezone.now()
        existing.expires_at = expires_at
        existing.business_contact_consent = existing.creator_contact_consent = False
        existing.business_approved_version = existing.creator_approved_version = 0
        existing.final_terms = ""
        existing.save()
        offer = existing
    else:
        try:
            with transaction.atomic():
                offer = MatchOffer.objects.create(
                    campaign=campaign,
                    channel=channel,
                    status="APPLIED",
                    source="CREATOR_APPLIED",
                    creator_fee=fee,
                    ppl_type=ppl_type,
                    idea=idea,
                    available_schedule=schedule,
                    shared_fields=fields,
                    share_consented_at=timezone.now(),
                    expires_at=expires_at,
                )
        except IntegrityError:
            raise ValidationError("이미 지원했거나 협의 중인 캠페인입니다.") from None
    notify(
        campaign.business.user,
        "business",
        "새 캠페인 지원이 도착했습니다. 지원 내용을 검토해 주세요.",
        target=f"offer:{offer.pk}",
    )
    log(request.user, "인플루언서 캠페인 지원", campaign=campaign)
    capture_event(request, "offer_created", created_offer_props(offer, campaign))
    return JsonResponse({"offer": offer_data(offer, "creator", request.user)}, status=201)


@surface_api("creator")
@require_GET
def collaboration(request, channel_id):
    require_verified_creator(request.user)
    channel = Channel.objects.get(pk=channel_id, user=request.user)
    profile, _ = CollaborationProfile.objects.get_or_create(channel=channel)
    prices = {item.ppl_type: item.amount for item in profile.prices.all()}
    registered = bool(prices) and profile.consented_at is not None
    exposed = channel.status == "CONNECTED" and registered and profile.discovery_paused_at is None
    return JsonResponse(
        {
            "profile": {
                # 구 클라이언트 호환용 파생값. 확정가 유무가 곧 참여 의사다.
                "available": exposed,
                "eligible": channel.status == "CONNECTED" and exposed,
                "registered": registered,
                "discovery_paused_at": profile.discovery_paused_at,
                "prices": prices,
                "analytics_consented": profile.analytics_consent_version == CONSENT_VERSION and bool(profile.analytics_consented_at),
                "analytics_enabled": settings.ADVERTISER_AUDIENCE_ENABLED,
            }
        }
    )


@surface_api("creator")
@require_GET
def collaboration_preview(request, channel_id):
    """광고주 디렉터리와 같은 직렬화 규칙으로 소유자에게 저장된 공개값을 보여준다."""
    require_verified_creator(request.user)
    channel = Channel.objects.get(pk=channel_id, user=request.user)
    profile = CollaborationProfile.objects.filter(channel=channel).first()
    if profile:
        channel.collaboration = profile
        creator = creator_channel_item(channel)
    else:
        creator = {
            **creator_base(channel),
            "avg_views": channel.avg_views,
            "avg_views_at": channel.avg_views_at,
            "prices": [],
            "my_proposal": None,
        }
    return JsonResponse({"creator": creator, "visible": channel_discoverable(channel)})


def clear_impact_fingerprint(channel, profile, offers):
    """확인창과 실제 삭제 사이의 조건·공유 대상 변화를 감지한다."""
    prices = sorted((price.ppl_type, price.amount) for price in profile.prices.all()) if profile else []
    snapshot = {
        "channel_status": channel.status,
        "consented_at": profile.consented_at.isoformat() if profile and profile.consented_at else None,
        "analytics_consented_at": profile.analytics_consented_at.isoformat() if profile and profile.analytics_consented_at else None,
        "discovery_paused_at": profile.discovery_paused_at.isoformat() if profile and profile.discovery_paused_at else None,
        "prices": prices,
        "offers": sorted((
            str(offer.pk), offer.status, offer.campaign.mode, offer.source,
            offer.share_consented_at.isoformat() if offer.share_consented_at else None,
        ) for offer in offers),
    }
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()


@surface_api("creator")
@require_GET
def collaboration_clear_impact(request, channel_id):
    require_verified_creator(request.user)
    channel = Channel.objects.get(pk=channel_id, user=request.user)
    profile = CollaborationProfile.objects.filter(channel=channel).first()
    offers = list(MatchOffer.objects.select_related("campaign").filter(channel=channel))
    blocked = any(offer.status == "SELECTED" and offer.campaign.mode == Campaign.Mode.DIRECT for offer in offers)
    shared = [offer for offer in offers if offer.status in VISIBLE_OFFERS and offer.status != "CONFIRMED" and offer.share_consented_at]
    withdrawn = sum(offer.campaign.mode == Campaign.Mode.DIRECT and offer.status in ("APPLIED", "INTERESTED") for offer in shared)
    token = signing.dumps({"channel": str(channel.pk), "fingerprint": clear_impact_fingerprint(channel, profile, offers)}, salt="matching.clear-impact.v1")
    return JsonResponse({"blocked": blocked, "shared_offer_count": len(shared), "withdrawn_application_count": withdrawn, "confirmation_token": token})


@surface_api("creator")
@require_POST
@transaction.atomic
def set_collaboration_visibility(request, channel_id):
    require_verified_creator(request.user)
    channel = Channel.objects.select_for_update().get(pk=channel_id, user=request.user)
    data = body(request)
    if type(data.get("visible")) is not bool:
        raise ValidationError("공개 상태를 선택해 주세요.")
    profile, _ = CollaborationProfile.objects.select_for_update().get_or_create(channel=channel)
    visible = data["visible"]
    if visible and (channel.status != "CONNECTED" or not channel_participating(channel)):
        raise ValidationError("연결된 채널에 확정가를 등록한 뒤 공개할 수 있습니다.")
    changed = (profile.discovery_paused_at is None) != visible
    if changed:
        profile.discovery_paused_at = None if visible else timezone.now()
        profile.save(update_fields=["discovery_paused_at", "updated_at"])
        capture_event(request, "channel_visibility_changed", {"state": "visible" if visible else "hidden"})
    return JsonResponse({"visible": channel_discoverable(channel), "discovery_paused_at": profile.discovery_paused_at})


@surface_api("creator")
@require_POST
@transaction.atomic
def save_collaboration(request, channel_id):
    require_verified_creator(request.user)
    channel = Channel.objects.select_for_update().get(pk=channel_id, user=request.user)
    profile, _ = CollaborationProfile.objects.get_or_create(channel=channel)
    data = body(request)
    if channel.status != "CONNECTED":
        raise ValidationError("연결된 채널에서만 매칭에 참여할 수 있습니다.")
    prices = clean_ppl_prices(data.get("prices"))
    was_exposed = profile.consented_at is not None and profile.prices.exists()
    profile.available = True
    profile.consented_at = timezone.now()
    if "analytics_consent" in data and type(data["analytics_consent"]) is not bool:
        raise ValidationError("시청자 통계 제공 동의를 확인해 주세요.")
    new_analytics_consent = settings.ADVERTISER_AUDIENCE_ENABLED and data.get("analytics_consent") is True and (profile.analytics_consent_version != CONSENT_VERSION or profile.analytics_consented_at is None)
    if new_analytics_consent:
        profile.analytics_consent_version = CONSENT_VERSION
        profile.analytics_consented_at = timezone.now()
    if profile.onboarded_at is None:
        profile.onboarded_at = timezone.now()
    profile.save()
    if new_analytics_consent:
        snapshot = MetricSnapshot.objects.filter(
            channel=channel, report="demographics", period=90,
            collected_at__gt=timezone.now() - timedelta(days=30),
        ).first()
        if snapshot:
            replace_audience_slices(channel.pk, snapshot.payload, snapshot.collected_at)
    profile.prices.all().delete()
    CollaborationPrice.objects.bulk_create(
        [
            CollaborationPrice(profile=profile, ppl_type=code, amount=amount)
            for code, amount in prices.items()
        ]
    )
    if not was_exposed:
        capture_event(request, "creator_matching_onboarded", {"ppl_types": sorted(prices)})
    return JsonResponse({"ok": True})


@surface_api("creator")
@require_POST
@transaction.atomic
def revoke_discovery_analytics(request, channel_id):
    require_verified_creator(request.user)
    Channel.objects.select_for_update().get(pk=channel_id, user=request.user)
    profile = CollaborationProfile.objects.select_for_update().get(channel_id=channel_id, channel__user=request.user)
    profile.analytics_consent_version = ""
    profile.analytics_consented_at = None
    profile.save(update_fields=["analytics_consent_version", "analytics_consented_at", "updated_at"])
    ChannelAudienceSlice.objects.filter(channel_id=channel_id).delete()
    return JsonResponse({"ok": True})


@surface_api("creator")
@require_POST
@transaction.atomic
def clear_collaboration(request, channel_id):
    """노출 중단과 미확정 광고주 공유 회수. 가격 삭제는 복원되지 않는다."""
    require_verified_creator(request.user)
    channel = Channel.objects.select_for_update().get(pk=channel_id, user=request.user)
    profile, _ = CollaborationProfile.objects.select_for_update().get_or_create(
        channel=channel
    )
    # Offer actions lock their own row. Serialize on the offer rows before checking
    # status; leave campaign audit writes until after commit to avoid lock inversion.
    channel_offers = list(
        MatchOffer.objects.select_for_update(of=("self",))
        .select_related("campaign__business")
        .filter(channel=channel)
        .order_by("pk")
    )
    # 구 클라이언트는 기존 계약을 유지한다. 새 확인창은 서명된 영향 버전을 필수로 보낸다.
    token = body(request).get("confirmation_token")
    if token is not None:
        try:
            confirmation = signing.loads(token, salt="matching.clear-impact.v1", max_age=600)
        except (signing.BadSignature, TypeError, ValueError):
            raise ValidationError("삭제 영향을 다시 확인해 주세요.") from None
        if confirmation != {"channel": str(channel.pk), "fingerprint": clear_impact_fingerprint(channel, profile, channel_offers)}:
            raise ValidationError("삭제 영향이 달라졌습니다. 다시 확인해 주세요.")
    if any(
        offer.status == "SELECTED" and offer.campaign.mode == Campaign.Mode.DIRECT
        for offer in channel_offers
    ):
        raise ValidationError(
            "협의 중인 직접 거래가 있어 노출을 중단할 수 없습니다."
            " 먼저 해당 제안을 철회한 뒤 중단해 주세요."
        )
    offers_to_handoff = [
        offer
        for offer in channel_offers
        if offer.status in VISIBLE_OFFERS
        and offer.status != "CONFIRMED"
        and offer.share_consented_at is not None
    ]
    was_exposed = profile.consented_at is not None and profile.prices.exists()
    handoff_campaign_ids = set()
    pitch_campaign_ids = set()
    profile.available = False
    profile.consented_at = None
    profile.analytics_consent_version = ""
    profile.analytics_consented_at = None
    profile.discovery_paused_at = None
    profile.save()
    ChannelAudienceSlice.objects.filter(channel=channel).delete()
    profile.prices.all().delete()
    direct_withdrawn_at = timezone.now()
    for offer in offers_to_handoff:
        direct = offer.campaign.mode == Campaign.Mode.DIRECT
        if direct and offer.status in ("APPLIED", "INTERESTED"):
            offer.status = "WITHDRAWN"
            offer.business_contact_consent = False
            offer.business_approved_version = 0
            offer.creator_approved_version = 0
            offer.updated_at = direct_withdrawn_at
            offer.save(
                update_fields=[
                    "status",
                    "business_contact_consent",
                    "business_approved_version",
                    "creator_approved_version",
                    "updated_at",
                ]
            )
            if offer.source == "CREATOR_PITCHED":
                pitch_campaign_ids.add(offer.campaign_id)
        if direct:
            message = (
                "인플루언서가 역제안과 정보 공유를 철회했습니다."
                if offer.source == "CREATOR_PITCHED"
                else "인플루언서가 정보 공유와 지원을 철회했습니다. 다른 후보와 협의할 수 있습니다."
            )
        else:
            message = "인플루언서가 후보 정보 공유를 철회했습니다. 포투런이 진행 여부를 확인합니다."
        notify(
            offer.campaign.business.user,
            "business",
            message,
            target=f"campaign:{offer.campaign_id}",
        )
        handoff_campaign_ids.add(offer.campaign_id)
    # 확정된 협업은 공유 철회 대상이 아니다.
    MatchOffer.objects.filter(channel=channel).exclude(status="CONFIRMED").update(
        shared_fields=[],
        share_consented_at=None,
        creator_contact_consent=False,
        business_contact_consent=False,
    )
    if was_exposed:
        capture_event(request, "creator_matching_paused")
    if handoff_campaign_ids:
        def record_handoffs():
            for campaign_id in sorted(handoff_campaign_ids):
                business_id = Campaign.objects.filter(pk=campaign_id).values_list(
                    "business_id", flat=True
                ).first()
                if business_id is None:
                    continue
                # Business endpoints lock BusinessAccount before Campaign.
                # Keep that order while re-fetching so an admin edit cannot be
                # overwritten and an OperationLog FK check cannot deadlock.
                with transaction.atomic():
                    business = BusinessAccount.objects.select_for_update().filter(
                        pk=business_id
                    ).first()
                    if business is None:
                        continue
                    campaign = (
                        Campaign.objects.select_for_update(of=("self",))
                        .filter(pk=campaign_id, business=business)
                        .first()
                    )
                    if campaign is None:
                        continue
                    log(
                        request.user,
                        "인플루언서 매칭 중단으로 후보 정보 공유 회수",
                        campaign=campaign,
                        business=business,
                    )
                    if campaign.pk in pitch_campaign_ids:
                        close_dormant_pitch_shell(campaign)

        transaction.on_commit(record_handoffs, robust=True)
    return JsonResponse({"ok": True})


ARCHIVED_OFFER_STATUSES = {"DECLINED", "WITHDRAWN", "EXPIRED"}


def business_offer_access_q(prefix=""):
    """광고주가 볼 수 있는 제안. 공유 철회는 종료 후에도 다시 노출하지 않는다."""
    return (
        Q(**{f"{prefix}share_consented_at__isnull": False, f"{prefix}status__in": VISIBLE_OFFERS | ARCHIVED_OFFER_STATUSES})
        | Q(**{f"{prefix}source": "BUSINESS_SOURCED", f"{prefix}status__in": ["SENT", "COUNTER"]})
    )


def get_offer(request, offer_id, side, lock=False):
    query = MatchOffer.objects.select_for_update(of=("self",)) if lock else MatchOffer.objects
    query = query.select_related("campaign__business__logo", "channel__user").defer("campaign__business__logo__content")
    if side == "business":
        return query.get(
            Q(pk=offer_id, campaign__business__user=request.user)
            & business_offer_access_q()
        )
    return query.exclude(status="DRAFT").get(pk=offer_id, channel__user=request.user)


def room_summary(offer, user):
    """방 목록 카드에 표시할 읽지 않은 수와 마지막 메시지. 목록 조회 시 미리 가져온다."""
    messages = list(offer.messages.all())
    cursor = next(
        (item for item in offer.read_cursors.all() if item.user_id == user.pk), None
    )
    last_read = cursor.last_read_id if cursor else 0
    unread = sum(
        1
        for message in messages
        if message.id > last_read and message.author_id != user.pk
    )
    last = messages[-1] if messages else None
    preview = ""
    if last:
        preview = last.text[:80] or ("파일을 보냈습니다" if last.payload.get("files") else "")
    return {
        "open": rooms.room_open(offer),
        "progress": offer.progress,
        "progress_label": offer.get_progress_display(),
        "unread": unread,
        "last_text": preview,
        "last_at": last.created_at if last else None,
        "has_text_message": any(message.kind == Message.Kind.TEXT for message in messages),
    }


def _verified_contact_email(user, contacts):
    """확인된 서비스 이메일. 목록 조회는 미리 가져온 값, 단건은 직접 조회한다."""
    if contacts is not None:
        preference = contacts.get(user.pk)
    else:
        preference = ContactPreference.objects.filter(user=user).first()
    if preference and preference.email_verified:
        return preference.email
    return ""


def offer_data(offer, side, user=None, ctx=None):
    from .logos import logo_url

    ctx = ctx or {}
    participating = ctx.get("participating")
    reputations = ctx.get("reputations", {})
    snapshots_map = ctx.get("snapshots")
    contacts_map = ctx.get("contacts")
    effective_schedule, pending_schedule = schedule_state(offer, side)
    if participating is not None:
        participating_now = offer.channel_id in participating
    elif offer.share_consented_at:
        participating_now = channel_participating(offer.channel)
    else:
        participating_now = False
    sharing = bool(
        offer.share_consented_at
        and participating_now
        and offer.channel.status == "CONNECTED"
        and offer.campaign.business.verified
    )
    # 광고주가 직접 고른 제안 대상은 공유 전에도 표시한다. 인증 데이터는 공유 후에만 연다.
    known = (
        sharing
        or side == "creator"
        or (side == "business" and offer.source == "BUSINESS_SOURCED")
    )
    metadata = offer.channel.metadata if known else {}
    reports = {}
    if side == "business" and settings.ADVERTISER_AUDIENCE_ENABLED and offer.campaign.business.verified and participating_now and audience_ready(offer.channel):
        reports = report_payloads(
            offer.channel,
            snapshots_map.get(offer.channel_id, []) if snapshots_map is not None else None,
        )
    elif side == "business" and sharing:
        if snapshots_map is not None:
            snapshots = snapshots_map.get(offer.channel_id, [])
        else:
            snapshots = offer.channel.snapshots.filter(
                period=28, collected_at__gt=timezone.now() - timedelta(days=30)
            )
        for snapshot in snapshots:
            if snapshots_map is not None and (
                snapshot.period != 28
                or snapshot.collected_at <= timezone.now() - timedelta(days=30)
            ):
                continue
            if (snapshot.report == "summary" and "summary" in offer.shared_fields) or (
                snapshot.report in ["demographics", "countries"]
                and "audience" in offer.shared_fields
            ):
                reports[snapshot.report] = {
                    **snapshot.payload,
                    "collected_at": snapshot.collected_at,
                }
    contacts = None
    if (
        offer.business_contact_consent
        and offer.creator_contact_consent
        and sharing
        and offer.status in ["SELECTED", "CONFIRMED"]
    ):
        contacts = {
            "business": offer.campaign.business.contact_email
            or _verified_contact_email(offer.campaign.business.user, contacts_map),
            "creator": _verified_contact_email(offer.channel.user, contacts_map),
        }
    if sharing and side == "business":
        if offer.channel_id in reputations:
            creator_reputation_value = reputations[offer.channel_id]
        else:
            creator_reputation_value = creator_reputation(offer.channel)
    else:
        creator_reputation_value = None
    return {
        "id": str(offer.pk),
        "updated_at": offer.updated_at,
        "campaign": campaign_data(offer.campaign, None, ctx),
        "company_name": offer.campaign.business.name,
        "company_logo_url": logo_url(offer.campaign.business, side),
        "company_website": offer.campaign.business.website,
        "channel_thumbnail": metadata.get("thumbnail"),
        "company_verification": offer.campaign.business.get_status_display(),
        "channel_title": metadata.get("title", "공유 승인 대기"),
        "channel_youtube_id": offer.channel.youtube_id if known else None,
        "status": offer.status,
        "status_label": offer.get_status_display(),
        "source": offer.source,
        "source_label": offer.get_source_display(),
        "proposed_fee_min": offer.proposed_fee_min,
        "proposed_fee_max": offer.proposed_fee_max,
        "creator_fee": offer.creator_fee,
        "ppl_type": offer.ppl_type,
        "ppl_type_label": PPL_TYPES[offer.ppl_type]["label"] if offer.ppl_type else None,
        "idea": offer.idea,
        "available_schedule": offer.available_schedule,
        "operator_note": offer.operator_note,
        "business_note": offer.business_note,
        "expires_at": offer.expires_at,
        "shared_fields": offer.shared_fields if sharing else [],
        "reports": reports,
        "final_terms": offer.final_terms,
        "terms_version": offer.terms_version,
        "business_approved_version": offer.business_approved_version,
        "creator_approved_version": offer.creator_approved_version,
        "contact_consent": offer.business_contact_consent
        if side == "business"
        else offer.creator_contact_consent,
        "contacts": contacts,
        "creator_reputation": creator_reputation_value,
        "room": room_summary(offer, user) if user else None,
        "schedule_effective": effective_schedule,
        "schedule_pending": pending_schedule,
        "next_action": offer_next_action(offer, side, effective_schedule, pending_schedule),
    }


OFFERS_PAGE_MAX = 200


def parse_offer_page(params):
    """제안 목록의 선택적 limit/offset. 파라미터가 없으면 전체를 둔다."""
    if params.get("limit") is None and params.get("offset") is None:
        return None, 0
    try:
        limit = min(max(int(params.get("limit", 50)), 1), OFFERS_PAGE_MAX)
        offset = max(int(params.get("offset", 0)), 0)
    except (TypeError, ValueError):
        raise ValidationError("목록 위치를 확인해 주세요.") from None
    return limit, offset


def attach_room_previews(offers):
    """목록 카드의 마지막 메시지만 한 쿼리로 채운다. 미리보기가 없는 본문은 읽지 않는다."""
    lasts = []
    for offer in offers:
        messages = offer.messages.all()
        if messages:
            lasts.append(messages[len(messages) - 1])
    if not lasts:
        return
    full = Message.objects.in_bulk([message.pk for message in lasts])
    for message in lasts:
        row = full.get(message.pk)
        if row is not None:
            message.text = row.text
            message.payload = row.payload


def offers_view(side):
    @surface_api(side)
    @require_GET
    def view(request):
        require_console_access(request.user, side)
        query = (
            MatchOffer.objects.select_related(
                "campaign__business__user", "campaign__business__logo", "channel__user", "channel__collaboration"
            )
            .defer("campaign__business__logo__content")
            .prefetch_related(
                Prefetch(
                    "messages",
                    queryset=Message.objects.order_by("id").only(
                        "id", "offer", "author", "kind", "created_at"
                    ),
                ),
                "read_cursors",
                "schedule_plans",
                "briefs",
                "submissions",
                "publication",
                "settlement",
            )
            .order_by("-created_at")
        )
        if side == "business":
            query = query.filter(
                Q(campaign__business__user=request.user)
                & business_offer_access_q()
            )
        else:
            query = query.filter(channel__user=request.user).exclude(status="DRAFT")
        campaign_id = request.GET.get("campaign_id")
        if campaign_id:
            try:
                uuid.UUID(str(campaign_id))
            except (ValueError, AttributeError, TypeError):
                raise ValidationError("요청을 확인해 주세요.") from None
            query = query.filter(campaign_id=campaign_id)
        limit, offset = parse_offer_page(request.GET)
        if limit is None:
            offers = list(query)
            has_more = False
        else:
            offers = list(query[offset : offset + limit + 1])
            has_more = len(offers) > limit
            offers = offers[:limit]
        attach_room_previews(offers)
        channels = list({offer.channel_id: offer.channel for offer in offers}.values())
        user_ids = {offer.channel.user_id for offer in offers} | {
            offer.campaign.business.user_id for offer in offers
        }
        ctx = {
            "participating": participating_channel_ids(channels),
            "reputations": (
                creator_reputation_map(channels) if side == "business" else {}
            ),
            "next_action": campaign_next_action_map(
                [offer.campaign for offer in offers]
            ),
            "snapshots": {},
            "contacts": {
                preference.user_id: preference
                for preference in ContactPreference.objects.filter(user_id__in=user_ids)
            }
            if user_ids
            else {},
        }
        if side == "business":
            for snapshot in MetricSnapshot.objects.filter(
                channel_id__in=[channel.pk for channel in channels], period__in=[28, 90]
            ):
                ctx["snapshots"].setdefault(snapshot.channel_id, []).append(snapshot)
        payload = {"offers": [offer_data(o, side, request.user, ctx) for o in offers]}
        if limit is not None:
            payload.update(
                {"has_more": has_more, "limit": limit, "offset": offset}
            )
        return JsonResponse(payload)

    return view


def chat_pins_view(side):
    @surface_api(side)
    @require_http_methods(["GET", "POST"])
    def view(request):
        from .inquiries import get_inquiry, visible

        require_console_access(request.user, side)
        if request.method == "GET":
            rows = list(ChatPin.objects.filter(user=request.user).order_by("-created_at"))
            offer_ids = [row.offer_id for row in rows if row.offer_id]
            campaign_ids = [row.campaign_id for row in rows if row.campaign_id]
            offers = MatchOffer.objects.filter(pk__in=offer_ids)
            if side == "business":
                offers = offers.filter(campaign__business__user=request.user).filter(business_offer_access_q())
            else:
                offers = offers.filter(channel__user=request.user).exclude(status="DRAFT")
            visible_offers = set(offers.values_list("pk", flat=True))
            visible_campaigns = (
                set(Campaign.objects.filter(
                    pk__in=campaign_ids, business__user=request.user,
                    mode=Campaign.Mode.OPERATOR,
                ).exclude(status=Campaign.Status.DRAFT).values_list("pk", flat=True))
                if side == "business" else set()
            )
            visible_inquiries = set(visible(request.user, side).exclude(status="LINKED").values_list("pk", flat=True))
            return JsonResponse({"pins": [
                f"offer:{row.offer_id}" if row.offer_id else f"inquiry:{row.inquiry_id}" if row.inquiry_id else f"consultation:{row.campaign_id}"
                for row in rows
                if row.offer_id in visible_offers or row.campaign_id in visible_campaigns or row.inquiry_id in visible_inquiries
            ]})

        data = body(request)
        thread = data.get("thread")
        pinned = data.get("pinned")
        if not isinstance(thread, str) or not isinstance(pinned, bool):
            raise ValidationError("고정할 대화를 확인해 주세요.")
        kind, separator, raw_id = thread.partition(":")
        if not separator or kind not in ("offer", "consultation", "inquiry"):
            raise ValidationError("고정할 대화를 확인해 주세요.")
        try:
            target_id = uuid.UUID(raw_id)
        except (ValueError, AttributeError):
            raise ValidationError("고정할 대화를 확인해 주세요.") from None
        if kind == "inquiry":
            inquiry = get_inquiry(request, target_id, side)
            target = {"offer": get_offer(request, inquiry.offer_id, side)} if inquiry.offer_id else {"inquiry": inquiry}
        elif kind == "offer":
            offer = get_offer(request, target_id, side)
            target = {"offer": offer}
        else:
            if side != "business":
                raise ValidationError("상담방을 확인해 주세요.")
            campaign = Campaign.objects.get(
                pk=target_id, business__user=request.user, mode=Campaign.Mode.OPERATOR
            )
            if campaign.status == Campaign.Status.DRAFT:
                raise ValidationError("상담방을 확인해 주세요.")
            target = {"campaign": campaign}
        if pinned:
            ChatPin.objects.get_or_create(user=request.user, **target)
        else:
            ChatPin.objects.filter(user=request.user, **target).delete()
        return JsonResponse({"thread": f"{kind}:{target_id}", "pinned": pinned})

    return view


def offer_action_view(side):
    @surface_api(side)
    @require_POST
    @transaction.atomic
    def view(request, offer_id):
        require_console_access(request.user, side)
        candidate = get_offer(request, offer_id, side)
        # 요청 단위 잠금으로 여러 후보가 동시에 확정되는 것을 막는다.
        campaign = Campaign.objects.select_for_update().get(pk=candidate.campaign_id)
        offer = get_offer(request, offer_id, side, lock=True)
        data = body(request)
        action = data.get("action")
        analytics_event = None
        analytics_props = {}
        if campaign.mode == "DIRECT" and action == "counter":
            raise ValidationError("협업방에서 조건을 직접 협의하고 응답 수정으로 전달해 주세요.")
        if action == "revoke_share" and side == "creator":
            if offer.status == "CONFIRMED":
                raise ValidationError(
                    "확정된 협업의 공유 철회는 포투런과 협의해 주세요."
                )
            offer.shared_fields, offer.share_consented_at, offer.creator_contact_consent = (
                [],
                None,
                False,
            )
            if campaign.mode == "DIRECT" and offer.status in ["APPLIED", "INTERESTED", "SELECTED"]:
                if offer.status == "SELECTED" and campaign.status == "NEGOTIATING":
                    campaign.status = "PROPOSED"
                    campaign.save(update_fields=["status", "updated_at"])
                offer.status = "WITHDRAWN"
                offer.business_contact_consent = False
                offer.business_approved_version = offer.creator_approved_version = 0
            elif offer.status == "APPLIED":
                # 검토 전 지원의 공유 철회는 지원 철회와 같다.
                offer.status = "WITHDRAWN"
            offer.save()
            pitched = offer.source == "CREATOR_PITCHED"
            notify(
                campaign.business.user,
                "business",
                "인플루언서가 역제안과 정보 공유를 철회했습니다."
                if pitched
                else "인플루언서가 정보 공유와 지원을 철회했습니다. 다른 후보와 협의할 수 있습니다."
                if campaign.mode == "DIRECT"
                else "인플루언서가 후보 정보 공유를 철회했습니다. 포투런이 진행 여부를 확인합니다.",
                target=f"campaign:{campaign.pk}" if campaign.mode == "DIRECT" else f"offer:{offer.pk}",
            )
            capture_event(
                request,
                "offer_withdrawn",
                {
                    "source": offer.source,
                    "campaign_id": campaign.pk,
                    "offer_id": offer.pk,
                },
            )
            if offer.status == "WITHDRAWN":
                close_dormant_pitch_shell(campaign)
            return JsonResponse({"ok": True})
        if campaign.status not in ACTIVE_CAMPAIGNS and not (
            action == "contact" and campaign.status == "AGREED"
        ):
            raise ValidationError("종료되었거나 조건이 확정된 요청입니다.")
        if not campaign.business.verified:
            raise ValidationError("광고주 인증을 다시 확인하고 있습니다. 확인 후 진행할 수 있습니다.")
        if (
            action != "contact"
            and offer.status != "SELECTED"
            and offer.expires_at <= timezone.now()
        ):
            if campaign.mode == "DIRECT" and offer.status == "APPLIED":
                raise ValidationError(
                    "지원 검토 기한이 지났습니다."
                    if side == "business"
                    else "지원 기한이 지났습니다. 다른 캠페인에 지원해 보세요."
                )
            if campaign.mode == "DIRECT":
                raise ValidationError("제안 기한이 지났습니다.")
            raise ValidationError("제안 기한이 지났습니다. 포투런에 재협의를 요청해 주세요.")
        if side == "creator" and action in ["interested", "counter", "decline"]:
            if offer.status not in ["SENT", "COUNTER", "INTERESTED"]:
                raise ValidationError("이미 협의가 시작된 제안입니다.")
            if action == "decline":
                offer.status, offer.shared_fields, offer.share_consented_at = "DECLINED", [], None
                analytics_event = "offer_declined"
            else:
                analytics_event, analytics_props = "offer_responded", {"response": action}
                if offer.channel.status != "CONNECTED" or not channel_participating(offer.channel):
                    raise ValidationError("매칭 참여와 채널 연결을 확인해 주세요.")
                fee = clean_exact_fee(data, "희망 보수")
                ppl_type = clean_ppl_type(data)
                idea, schedule = (
                    str(data.get("idea", "")).strip(),
                    str(data.get("available_schedule", "")).strip(),
                )
                fields = data.get("shared_fields", [])
                if (
                    not idea
                    or len(idea) > 5000
                    or not schedule
                    or len(schedule) > 300
                    or not isinstance(fields, list)
                    or not set(fields).issubset(SHARED_FIELDS)
                ):
                    raise ValidationError(
                        "희망 보수·유형·아이디어·일정과 올바른 공유 항목을 입력해 주세요."
                    )
                offer.creator_fee = fee
                offer.ppl_type = ppl_type
                offer.idea, offer.available_schedule = idea, schedule
                offer.status = "INTERESTED" if action == "interested" else "COUNTER"
                offer.shared_fields = fields if action == "interested" else []
                offer.share_consented_at = timezone.now() if action == "interested" else None
                if action == "interested":
                    campaign.status = "PROPOSED"
                    campaign.save()
                    notify(
                        campaign.business.user,
                        "business",
                        "참여 의향을 확인한 인플루언서 후보가 도착했습니다.",
                        target=f"offer:{offer.pk}",
                    )
                else:
                    notify(
                        campaign.business.user,
                        "business",
                        "인플루언서가 조건 조율을 요청했습니다. 제안 내용을 확인해 주세요.",
                        target=f"offer:{offer.pk}",
                    )
            log(request.user, "인플루언서 제안 응답: " + action, campaign=campaign)
        elif side == "business" and action == "select":
            if (
                offer.status != "INTERESTED"
                or campaign.offers.filter(status="SELECTED").exclude(pk=offer.pk).exists()
            ):
                raise ValidationError(
                    "한 번에 한 후보와 협의를 진행합니다. 변경은 포투런에 요청해 주세요."
                )
            if (
                not channel_participating(offer.channel)
                or offer.channel.status != "CONNECTED"
            ):
                raise ValidationError("인플루언서의 참여 조건을 다시 확인해야 합니다.")
            offer.status, campaign.status = "SELECTED", "NEGOTIATING"
            analytics_event, analytics_props = "offer_selected", {"action": "select"}
            campaign.save()
            notify(
                offer.channel.user,
                "creator",
                "광고주가 협의를 요청했습니다. 최종 조건을 직접 협의해 주세요."
                if campaign.mode == "DIRECT"
                else "광고주가 협의를 요청했습니다. 포투런이 최종 조건을 조율합니다.",
                target=f"offer:{offer.pk}",
            )
            log(request.user, "광고주 후보 협의 요청", campaign=campaign)
        elif side == "business" and action in ["shortlist", "decline"]:
            if offer.status != "APPLIED":
                raise ValidationError("검토 대기 중인 지원에만 사용할 수 있습니다.")
            if action == "shortlist" and (
                offer.channel.status != "CONNECTED"
                or not channel_participating(offer.channel)
            ):
                raise ValidationError("인플루언서의 참여 조건을 다시 확인해야 합니다.")
            pitched = offer.source == "CREATOR_PITCHED"
            if action == "decline":
                offer.status = "DECLINED"
                analytics_event = "offer_declined"
                notify(
                    offer.channel.user,
                    "creator",
                    "역제안 검토가 종료되었습니다. 다른 광고주에 역제안해 보세요."
                    if pitched
                    else "캠페인 지원 검토가 종료되었습니다. 다른 캠페인 지원을 기다립니다.",
                    target=f"offer:{offer.pk}",
                )
                log(request.user, "광고주 캠페인 지원 거절", campaign=campaign)
            else:
                offer.status = "INTERESTED"
                analytics_event, analytics_props = "offer_selected", {"action": "shortlist"}
                if campaign.status in ["RECEIVED", "SOURCING"]:
                    campaign.status = "PROPOSED"
                    campaign.save()
                notify(
                    offer.channel.user,
                    "creator",
                    "광고주가 역제안을 확인했습니다. 채팅에서 조건을 협의해 주세요."
                    if pitched
                    else "광고주가 지원을 확인하고 협업방을 열었습니다. 조건을 협의해 주세요.",
                    target=f"offer:{offer.pk}",
                )
                log(request.user, "광고주 캠페인 지원 숏리스트", campaign=campaign)
        elif side == "creator" and action == "withdraw":
            if offer.status != "APPLIED":
                raise ValidationError("검토 대기 중인 지원만 철회할 수 있습니다.")
            offer.status = "WITHDRAWN"
            analytics_event = "offer_withdrawn"
            notify(
                campaign.business.user,
                "business",
                "인플루언서가 역제안을 철회했습니다."
                if offer.source == "CREATOR_PITCHED"
                else "인플루언서가 캠페인 지원을 철회했습니다.",
                target=f"offer:{offer.pk}",
            )
            log(request.user, "인플루언서 캠페인 지원 철회", campaign=campaign)
        elif side == "creator" and action == "update_application":
            if offer.status != "APPLIED":
                raise ValidationError("검토 대기 중인 지원만 수정할 수 있습니다.")
            if (
                offer.channel.status != "CONNECTED"
                or not channel_participating(offer.channel)
            ):
                raise ValidationError("연결된 채널의 매칭 참여 조건을 먼저 저장해 주세요.")
            fee, ppl_type, idea, schedule, fields = clean_application_pitch(data)
            offer.creator_fee = fee
            offer.ppl_type = ppl_type
            offer.idea, offer.available_schedule = idea, schedule
            offer.shared_fields = fields
            # 수정은 공유 재확인이다. 중단 후 재개한 지원도 다시 광고주에 보인다.
            offer.share_consented_at = timezone.now()
            notify(
                campaign.business.user,
                "business",
                "인플루언서가 역제안 내용을 수정했습니다."
                if offer.source == "CREATOR_PITCHED"
                else "인플루언서가 캠페인 지원 내용을 수정했습니다.",
                target=f"offer:{offer.pk}",
            )
            log(request.user, "인플루언서 캠페인 지원 수정", campaign=campaign)
        elif side == "business" and action == "withdraw":
            if offer.source != "BUSINESS_SOURCED" or offer.status not in [
                "SENT",
                "INTERESTED",
            ]:
                raise ValidationError("응답 대기 중인 직접 제안만 철회할 수 있습니다.")
            offer.status = "WITHDRAWN"
            analytics_event = "offer_withdrawn"
            notify(
                offer.channel.user,
                "creator",
                "광고주가 직접 제안을 철회했습니다.",
                target=f"offer:{offer.pk}",
            )
            log(request.user, "광고주 직접 제안 철회", campaign=campaign)
        elif action == "propose_terms":
            if offer.status != "SELECTED":
                raise ValidationError("협의 중인 후보의 최종 조건만 제안할 수 있습니다.")
            if campaign.mode != "DIRECT":
                raise ValidationError("최종 조건은 포투런이 등록합니다.")
            if (
                offer.channel.status != "CONNECTED"
                or not channel_participating(offer.channel)
            ):
                raise ValidationError(
                    "인플루언서의 참여 조건을 다시 확인해야 합니다."
                    if side == "business"
                    else "채널 연결과 매칭 참여를 확인해 주세요."
                )
            terms = str(data.get("final_terms", "")).strip()
            if not terms or len(terms) > 5000:
                raise ValidationError("최종 조건을 1~5000자로 입력해 주세요.")
            offer.final_terms = terms
            offer.terms_version += 1
            offer.business_approved_version = offer.creator_approved_version = 0
            rooms.card(
                offer,
                request.user,
                side,
                "terms",
                f"최종 거래 조건 v{offer.terms_version}이 제안되었습니다. 양쪽이 확인하면 확정됩니다.",
                {"terms_version": offer.terms_version},
            )
            log(request.user, f"{side} 최종 조건 제안 v{offer.terms_version}", campaign=campaign)
            analytics_event = "offer_terms_proposed"
        elif action == "approve_terms":
            if (
                offer.status != "SELECTED"
                or not offer.final_terms
                or not offer.terms_version
                or int(data.get("terms_version", -1)) != offer.terms_version
            ):
                raise ValidationError("최종 조건이 변경되었습니다. 최신 내용을 확인해 주세요.")
            if (
                offer.channel.status != "CONNECTED"
                or not channel_participating(offer.channel)
            ):
                raise ValidationError(
                    "인플루언서의 참여 조건을 다시 확인해야 합니다."
                    if side == "business"
                    else "채널 연결과 매칭 참여를 확인해 주세요."
                )
            if side == "business":
                offer.business_approved_version = offer.terms_version
            else:
                offer.creator_approved_version = offer.terms_version
            mutual = (
                offer.business_approved_version
                == offer.creator_approved_version
                == offer.terms_version
            )
            if not mutual:
                peer_user = offer.channel.user if side == "business" else campaign.business.user
                peer_surface = "creator" if side == "business" else "business"
                peer_text = (
                    "광고주가 최종 조건을 승인했습니다. 내용을 확인한 뒤 승인해 주세요."
                    if side == "business"
                    else "인플루언서가 최종 조건을 승인했습니다. 내용을 확인한 뒤 승인해 주세요."
                )
                notify(peer_user, peer_surface, peer_text, target=f"offer:{offer.pk}")
            log(request.user, f"{side} 최종 조건 승인 v{offer.terms_version}", campaign=campaign)
            analytics_event = "offer_terms_approved"
        elif action == "contact":
            if offer.status not in ["SELECTED", "CONFIRMED"]:
                raise ValidationError("협의 중인 후보와만 연락처 공유를 승인할 수 있습니다.")
            # 철회는 언제나 허용하고, 승인만 참여 조건을 요구한다.
            if data.get("consent") is True and (
                offer.channel.status != "CONNECTED"
                or not channel_participating(offer.channel)
            ):
                raise ValidationError(
                    "인플루언서의 참여 조건을 다시 확인해야 합니다."
                    if side == "business"
                    else "채널 연결과 매칭 참여를 확인해 주세요."
                )
            if data.get("consent") is True:
                preference = (
                    ContactPreference.objects.filter(user=request.user, email_verified=True)
                    .exclude(email="")
                    .exists()
                )
                company_email = side == "business" and bool(campaign.business.contact_email)
                if not preference and not company_email:
                    raise ValidationError(
                        "확인된 이메일이 없어 연락처를 공유할 수 없습니다. 카카오 계정의 이메일 제공에 동의하거나 운영진에게 문의해 주세요."
                    )
            was_mutual = offer.business_contact_consent and offer.creator_contact_consent
            if side == "business":
                offer.business_contact_consent = data.get("consent") is True
            else:
                offer.creator_contact_consent = data.get("consent") is True
            if offer.business_contact_consent and offer.creator_contact_consent and not was_mutual:
                peer_user = offer.channel.user if side == "business" else campaign.business.user
                peer_surface = "creator" if side == "business" else "business"
                notify(
                    peer_user,
                    peer_surface,
                    "양쪽이 승인해 확인된 이메일이 공유됩니다.",
                    target=f"offer:{offer.pk}",
                )
        else:
            raise ValidationError("사용할 수 없는 제안 작업입니다.")
        offer.save()
        if action in ("decline", "withdraw") and offer.status in (
            "DECLINED",
            "WITHDRAWN",
        ):
            close_dormant_pitch_shell(campaign)
        confirm_if_approved(offer)
        offer_props = {
            "source": offer.source,
            "campaign_id": campaign.pk,
            "offer_id": offer.pk,
        }
        if analytics_event in ("offer_terms_proposed", "offer_terms_approved"):
            analytics_props = {**analytics_props, "terms_version": offer.terms_version}
        if analytics_event == "offer_responded" and offer.ppl_type:
            analytics_props = {**analytics_props, "ppl_type": offer.ppl_type}
        if analytics_event is not None:
            capture_event(
                request, analytics_event, {**offer_props, **analytics_props}
            )
        if action == "approve_terms" and offer.status == "CONFIRMED":
            capture_event(request, "offer_confirmed", offer_props)
        return JsonResponse({"ok": True})

    return view


def schedule_propose_view(side):
    @surface_api(side)
    @require_POST
    @transaction.atomic
    def view(request, offer_id):
        require_console_access(request.user, side)
        offer = get_offer(request, offer_id, side, lock=True)
        if offer.status not in (MatchOffer.Status.SELECTED, MatchOffer.Status.CONFIRMED):
            raise ValidationError("협의 중인 협업에만 일정안을 제안할 수 있습니다.")
        if offer.campaign.mode != "DIRECT":
            raise ValidationError("일정안은 포투런이 제안합니다.")
        if offer.campaign.status in ["CLOSED", "COMPLETED"]:
            raise ValidationError("종료된 협업의 일정은 변경할 수 없습니다.")
        rooms.propose_schedule_plan(offer, request.user, side, body(request))
        return JsonResponse({"schedule": schedule_state(offer, side)}, status=201)

    return view


def schedule_ack_view(side):
    @surface_api(side)
    @require_POST
    @transaction.atomic
    def view(request, offer_id):
        require_console_access(request.user, side)
        offer = get_offer(request, offer_id, side, lock=True)
        if offer.status not in (MatchOffer.Status.SELECTED, MatchOffer.Status.CONFIRMED):
            raise ValidationError("협의 중인 협업의 일정만 확인할 수 있습니다.")
        if offer.campaign.status in ["CLOSED", "COMPLETED"]:
            raise ValidationError("종료된 협업의 일정은 변경할 수 없습니다.")
        plan = current_schedule_plans(offer).select_for_update().order_by("-version").first()
        if not plan:
            raise ValidationError("확인할 일정안이 없습니다.")
        try:
            version = int(body(request).get("version", 0))
        except (TypeError, ValueError):
            raise ValidationError("일정안 버전을 확인해 주세요.") from None
        if version != plan.version:
            raise ValidationError("최신 일정안을 다시 확인해 주세요.")
        field = "business_approved_at" if side == "business" else "creator_approved_at"
        if not getattr(plan, field):
            setattr(plan, field, timezone.now())
            plan.save(update_fields=[field])
            rooms.record(offer, f"협업 일정안 v{plan.version}을 {('광고주' if side == 'business' else '인플루언서')}가 확인했습니다.")
            if plan.confirmed:
                rooms.record(offer, f"협업 일정안 v{plan.version}의 기한이 양측 확인으로 확정되었습니다.")
        return JsonResponse({"schedule": schedule_state(offer, side)})

    return view


def room_view(side):
    @surface_api(side)
    @require_GET
    def view(request, offer_id):
        require_console_access(request.user, side)
        offer = get_offer(request, offer_id, side)
        try:
            after = max(0, int(request.GET.get("after", 0)))
            before = max(0, int(request.GET.get("before", 0)))
        except (TypeError, ValueError):
            after = before = 0
        return JsonResponse(
            {
                # 증분 조회는 대화 상태만 보내고 제안 정보는 첫 로드에만 담는다.
                "offer": (
                    None if (after or before) else offer_data(offer, side, request.user)
                ),
                "room": rooms.room_state(offer, request.user, side, after, before),
            }
        )

    return view


def room_messages_view(side):
    @surface_api(side)
    @require_POST
    @transaction.atomic
    def view(request, offer_id):
        require_console_access(request.user, side)
        offer = get_offer(request, offer_id, side, lock=True)
        data = body(request)
        text = str(data.get("text", "")).strip()
        client_key = str(data.get("client_key", "")).strip()
        # 이미 연결된 첨부도 같은 전송 재시도에서는 기존 메시지를 돌려준다.
        # 새 전송에 대한 첨부 소유권·재사용 검증은 아래에서 그대로 적용한다.
        if client_key and len(client_key) <= 64:
            existing = offer.messages.filter(author=request.user, client_key=client_key).first()
            if existing:
                return JsonResponse({"message": rooms.message_data(existing, request.user)})
        if not rooms.room_open(offer):
            raise ValidationError("대화를 남길 수 있는 협업이 아닙니다.")
        files = rooms.attach_files(offer, request.user, data.get("file_ids") or [])
        if not text and not files:
            raise ValidationError("메시지나 첨부 파일을 입력해 주세요.")
        if len(text) > rooms.MESSAGE_LIMIT:
            raise ValidationError("메시지는 3000자 이하로 입력해 주세요.")
        if len(client_key) > 64:
            raise ValidationError("잘못된 요청입니다.")
        message, created = rooms.post_message(
            offer, request.user, side, text, client_key, files
        )
        if created:
            capture_event(
                request,
                "room_message_sent",
                {"kind": message.kind, "offer_id": offer.pk},
            )
        return JsonResponse(
            {"message": rooms.message_data(message, request.user)},
            status=201 if created else 200,
        )

    return view


def room_read_view(side):
    @surface_api(side)
    @require_POST
    def view(request, offer_id):
        require_console_access(request.user, side)
        offer = get_offer(request, offer_id, side)
        rooms.mark_read(offer, request.user, body(request).get("last_read_id", 0))
        return JsonResponse({"ok": True})

    return view


def room_progress_view(side):
    @surface_api(side)
    @require_POST
    @transaction.atomic
    def view(request, offer_id):
        require_console_access(request.user, side)
        offer = get_offer(request, offer_id, side, lock=True)
        data = body(request)
        progress_action = str(data.get("action", ""))
        rooms.apply_action(offer, request.user, side, progress_action, data)
        if progress_action in {"share_brief", "acknowledge_brief", "submit_work", "review", "resolve_comment", "report_live", "verify_live"}:
            capture_event(request, "room_workflow_completed", {"action": progress_action, "offer_id": offer.pk})
        if progress_action in ("report_settlement", "confirm_settlement"):
            amount = (
                Settlement.objects.filter(offer=offer)
                .values_list("amount", flat=True)
                .first()
            )
            capture_event(
                request,
                "settlement_reported"
                if progress_action == "report_settlement"
                else "settlement_confirmed",
                {"amount": amount, "offer_id": offer.pk},
            )
        return JsonResponse(
            {"room": rooms.room_state(offer, request.user, side)}
        )

    return view


def room_file_upload_view(side):
    @surface_api(side)
    @require_POST
    @transaction.atomic
    def view(request, offer_id):
        require_console_access(request.user, side)
        offer = get_offer(request, offer_id, side, lock=True)
        item = rooms.store_file(offer, request.user, request.FILES.get("file"))
        return JsonResponse({"file": rooms.file_data(item)}, status=201)

    return view


def room_file_download_view(side):
    """방 참여자만 첨부 자료를 내려받는다. 본문은 항상 첨부 응답으로만 보낸다."""

    @surface_api(side)
    @require_GET
    def view(request, offer_id, file_id):
        require_console_access(request.user, side)
        offer = get_offer(request, offer_id, side)
        item = offer.files.get(pk=file_id)
        response = HttpResponse(bytes(item.content), content_type=item.content_type)
        response["Content-Disposition"] = content_disposition_header(
            True, item.filename
        )
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "sandbox"
        return response

    return view


def quick_phrases_view(side):
    @surface_api(side)
    @require_http_methods(["GET", "POST"])
    def view(request):
        require_console_access(request.user, side)
        if request.method == "GET":
            return JsonResponse(
                {
                    "phrases": [
                        {"id": item.pk, "text": item.text}
                        for item in QuickPhrase.objects.filter(
                            user=request.user, surface=side
                        ).order_by("created_at")
                    ]
                }
            )
        phrase = rooms.save_phrase(
            request.user, side, str(body(request).get("text", ""))
        )
        return JsonResponse({"phrase": {"id": phrase.pk, "text": phrase.text}}, status=201)

    return view


def quick_phrase_delete_view(side):
    @surface_api(side)
    @require_POST
    def view(request, phrase_id):
        require_console_access(request.user, side)
        QuickPhrase.objects.filter(
            pk=phrase_id, user=request.user, surface=side
        ).delete()
        return JsonResponse({"ok": True})

    return view


def parse_context_id(value):
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        raise ValidationError("신고·차단 대상을 확인해 주세요.") from None


def report_target(request, side, data):
    """신고 대상 제안·캠페인과 피신고자를 참여자 기준으로 확인한다.

    상대방의 사용자 ID를 주고받지 않고, 서버가 권한 있는 제안·캠페인에서
    피신고자를 찾는다. 광고주는 본인 캠페인이라 제안으로만 신고한다.
    """
    offer = None
    if data.get("inquiry_id"):
        from .inquiries import get_inquiry

        inquiry = get_inquiry(request, parse_context_id(data["inquiry_id"]), side)
        return None, inquiry.campaign, inquiry.channel.user if side == "business" else inquiry.business.user
    if data.get("offer_id"):
        offer = get_offer(request, parse_context_id(data.get("offer_id")), side)
        campaign = offer.campaign
    elif data.get("campaign_id"):
        campaign_id = parse_context_id(data.get("campaign_id"))
        if side == "business":
            raise ValidationError("제안을 선택해 신고해 주세요.")
        engaged = (
            MatchOffer.objects.select_related("campaign__business")
            .filter(campaign_id=campaign_id, channel__user=request.user)
            .exclude(status="DRAFT")
            .first()
        )
        if not engaged:
            raise MatchOffer.DoesNotExist
        campaign = engaged.campaign
    else:
        raise ValidationError("신고할 제안 또는 캠페인을 선택해 주세요.")
    if side == "business":
        reported = offer.channel.user
    else:
        reported = campaign.business.user
    if reported.pk == request.user.pk:
        raise ValidationError("본인은 신고할 수 없습니다.")
    return offer, campaign, reported


def report_data(item):
    return {
        "id": item.pk,
        "reason": item.reason,
        "reason_label": item.get_reason_display(),
        "status": item.status,
        "status_label": item.get_status_display(),
        "offer_id": str(item.offer_id) if item.offer_id else None,
        "campaign_id": str(item.campaign_id) if item.campaign_id else None,
        "created_at": item.created_at,
    }


def reports_view(side):
    @surface_api(side)
    @require_http_methods(["GET", "POST"])
    def view(request):
        require_console_access(request.user, side)
        if request.method == "GET":
            return JsonResponse(
                {
                    "reports": [
                        report_data(item)
                        for item in Report.objects.filter(reporter=request.user).order_by(
                            "-created_at"
                        )[:100]
                    ]
                }
            )
        data = body(request)
        reason = str(data.get("reason", "")).upper()
        if reason not in {choice for choice, _ in Report.Reason.choices}:
            raise ValidationError("신고 사유를 선택해 주세요.")
        detail = str(data.get("detail", "")).strip()
        if len(detail) > 1000:
            raise ValidationError("신고 내용은 1000자 이하로 입력해 주세요.")
        day_ago = timezone.now() - timedelta(days=1)
        if (
            Report.objects.filter(reporter=request.user, created_at__gt=day_ago).count()
            >= MAX_REPORTS_PER_DAY
        ):
            raise ValidationError("오늘 신고 가능한 횟수를 초과했습니다.")
        offer, campaign, reported = report_target(request, side, data)
        try:
            with transaction.atomic():
                report = Report.objects.create(
                    inquiry_id=data.get("inquiry_id") or None,
                    reporter=request.user,
                    reported_user=reported,
                    offer=offer,
                    campaign=campaign,
                    reason=reason,
                    detail=detail,
                )
        except IntegrityError:
            raise ValidationError("이미 신고한 내용입니다.") from None
        log(request.user, "직접 거래 신고 접수", campaign=campaign)
        capture_event(
            request,
            "safety_report_created",
            {
                "reason": reason,
                "offer_id": offer.pk if offer else None,
                "campaign_id": campaign.pk if campaign else None,
            },
        )
        return JsonResponse({"report": report_data(report)}, status=201)

    return view


def block_target(request, side, data):
    """차단할 상대방을 권한 있는 제안에서 찾는다."""
    if data.get("inquiry_id"):
        from .inquiries import get_inquiry

        inquiry = get_inquiry(request, parse_context_id(data["inquiry_id"]), side)
        return inquiry, inquiry.channel.user if side == "business" else inquiry.business.user
    if not data.get("offer_id"):
        raise ValidationError("차단할 상대방의 제안을 선택해 주세요.")
    offer = get_offer(request, parse_context_id(data.get("offer_id")), side)
    if side == "business":
        return offer, offer.channel.user
    return offer, offer.campaign.business.user


def block_data(item, side):
    if side == "business":
        channel = (
            Channel.objects.filter(user=item.blocked_user).order_by("created_at").first()
        )
        display = (channel.metadata.get("title") if channel else "") or "차단한 인플루언서"
    else:
        business = BusinessAccount.objects.filter(user=item.blocked_user).first()
        display = (business.name if business else "") or "차단한 광고주"
    return {"id": item.pk, "display": display, "created_at": item.created_at}


def blocks_view(side):
    @surface_api(side)
    @require_http_methods(["GET", "POST"])
    def view(request):
        require_console_access(request.user, side)
        if request.method == "GET":
            return JsonResponse(
                {
                    "blocks": [
                        block_data(item, side)
                        for item in Block.objects.filter(user=request.user).order_by(
                            "-created_at"
                        )[:100]
                    ]
                }
            )
        offer, counterpart = block_target(request, side, body(request))
        if counterpart.pk == request.user.pk:
            raise ValidationError("본인은 차단할 수 없습니다.")
        try:
            with transaction.atomic():
                block = Block.objects.create(user=request.user, blocked_user=counterpart)
        except IntegrityError:
            raise ValidationError("이미 차단한 상대방입니다.") from None
        log(request.user, "직접 거래 상대방 차단", campaign=offer.campaign)
        return JsonResponse({"block": block_data(block, side)}, status=201)

    return view


def block_delete_view(side):
    @surface_api(side)
    @require_POST
    def view(request, block_id):
        require_console_access(request.user, side)
        Block.objects.filter(pk=block_id, user=request.user).delete()
        return JsonResponse({"ok": True})

    return view


def _room_updates(offer_id, last_id, user_id, side, session_key):
    """각 조회 전에 현재 세션과 제안 접근 권한을 다시 확인한다."""
    if not session_key:
        return None
    session = import_module(settings.SESSION_ENGINE).SessionStore(session_key=session_key)
    user = get_user(SimpleNamespace(session=session))
    model = BusinessAccount if side == "business" else CreatorProfile
    if not user.is_authenticated or user.pk != user_id or not model.objects.filter(user=user).exists():
        return None
    try:
        get_offer(SimpleNamespace(user=user), offer_id, side)
    except ObjectDoesNotExist:
        return None

    # 동의 철회가 위의 권한 검사 직후 커밋돼도 메시지 조회에서 다시 제외한다.
    query = rooms.Message.objects.filter(offer_id=offer_id, id__gt=last_id)
    if side == "business":
        query = query.filter(offer__campaign__business__user_id=user_id).filter(
            business_offer_access_q("offer__")
        )
    else:
        query = query.filter(offer__channel__user_id=user_id).exclude(offer__status="DRAFT")

    rows = []
    for message in query.order_by("id")[:100]:
        rows.append(
            {
                "id": message.pk,
                "kind": message.kind,
                "side": message.side,
                "text": message.text,
                "payload": message.payload,
                "mine": message.author_id == user_id if message.author_id else False,
                "created_at": message.created_at.isoformat(),
            }
        )
    return rows


def room_events_view(side):
    """협업방 새 메시지를 SSE로 전달한다. 연결은 최대 5분, 이후 클라이언트가 재접속한다."""

    async def view(request, offer_id):
        if request.method != "GET":
            return HttpResponseNotAllowed(["GET"])
        expected = (
            settings.ADVERTISER_SITE_URL
            if side == "business"
            else settings.INFLUENCER_SITE_URL
        )
        if not host_matches_surface(request.get_host(), expected):
            return error("WRONG_SURFACE", 404)
        user = await sync_to_async(
            lambda: request.user if request.user.is_authenticated else None
        )()
        model = BusinessAccount if side == "business" else CreatorProfile
        if not user or not await model.objects.filter(user=user).aexists():
            return error("LOGIN_REQUIRED", 401)
        if side == "creator" and not await sync_to_async(creator_verified)(user):
            return error("VERIFICATION_REQUIRED", 403)
        if side == "business":
            business = await BusinessAccount.objects.filter(user=user).afirst()
            if not business or not business.verified:
                return error("VERIFICATION_REQUIRED", 403)
        try:
            offer = await sync_to_async(get_offer)(request, offer_id, side)
        except ObjectDoesNotExist:
            return error("NOT_FOUND", 404)
        try:
            last_id = max(
                0,
                int(
                    request.headers.get("Last-Event-ID")
                    or request.GET.get("after", 0)
                ),
            )
        except (TypeError, ValueError):
            last_id = 0

        async def stream():
            last, tick = last_id, 0
            deadline = time.monotonic() + 300
            session_key = request.session.session_key
            try:
                while time.monotonic() < deadline:
                    rows = await sync_to_async(_room_updates)(
                        offer.pk, last, user.pk, side, session_key
                    )
                    if rows is None:
                        break
                    for row in rows:
                        last = row["id"]
                        yield "id: {}\ndata: {}\n\n".format(
                            row["id"], json.dumps(row, ensure_ascii=False)
                        )
                    tick += 1
                    if tick % 8 == 0:
                        yield ": ping\n\n"
                    await asyncio.sleep(2)
                    await sync_to_async(close_old_connections)()
                yield "event: close\ndata: {}\n\n"
            finally:
                # 클라이언트 중단·종료 시 스레드 풀이 쥐고 있는 DB 연결을 반환한다.
                await sync_to_async(close_old_connections)()

        response = StreamingHttpResponse(stream(), content_type="text/event-stream")
        response["Cache-Control"] = "private, no-store"
        response["X-Accel-Buffering"] = "no"
        return response

    return view


NOTIFICATION_PAGE_SIZE = 30


def notifications_view(side):
    @surface_api(side)
    @require_GET
    def view(request):
        require_console_access(request.user, side)
        before = request.GET.get("before")
        after = request.GET.get("after")
        try:
            before_id = int(before) if before else 0
            after_id = int(after) if after else 0
        except (TypeError, ValueError):
            raise ValidationError("알림 위치를 확인해 주세요.") from None
        query = Notification.objects.filter(user=request.user, surface=side).order_by("-id")
        unread_count = query.filter(read_at__isnull=True).count()
        if before_id:
            page = list(
                query.filter(id__lt=before_id).values(
                    "id", "text", "target", "read_at", "created_at"
                )[: NOTIFICATION_PAGE_SIZE + 1]
            )
            has_more = len(page) > NOTIFICATION_PAGE_SIZE
        elif after_id:
            page = list(
                query.filter(id__gt=after_id)
                .order_by("id")
                .values("id", "text", "target", "read_at", "created_at")[
                    : NOTIFICATION_PAGE_SIZE + 1
                ]
            )
            has_more = False
        else:
            page = list(
                query.values("id", "text", "target", "read_at", "created_at")[
                    : NOTIFICATION_PAGE_SIZE + 1
                ]
            )
            has_more = len(page) > NOTIFICATION_PAGE_SIZE
        return JsonResponse(
            {
                "notifications": page[:NOTIFICATION_PAGE_SIZE],
                "has_more": has_more,
                "unread_count": unread_count,
            }
        )

    return view


def read_notification_view(side):
    @surface_api(side)
    @require_POST
    def view(request, notification_id):
        require_console_access(request.user, side)
        notification = Notification.objects.get(pk=notification_id, user=request.user, surface=side)
        notification.read_at = timezone.now()
        notification.save(update_fields=["read_at"])
        return JsonResponse({"ok": True})

    return view
