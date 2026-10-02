"""각 진입점에서 본인의 광고주·협업·제안만 읽고 변경한다."""

import asyncio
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
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import IntegrityError, close_old_connections, transaction
from django.db.models import (
    Case,
    F,
    FloatField,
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
from billing.errors import BillingError
from config.analytics import capture_event, current_analytics_id
from config.performance import JsonResponse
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
    current_consent_version,
    fresh_average_views,
    parse_target,
    replace_audience_slices,
    report_payloads,
    target_cpv,
    target_share_subquery,
)
from .collaboration_state import is_closed_offer
from .constants import (
    APPLICATION_REVIEW_DAYS,
    MAX_BUSINESS_PROPOSALS_PER_DAY,
    MAX_REPORTS_PER_DAY,
    PPL_TYPE_ORDER,
    PPL_TYPES,
)
from .discovery import (
    CREATOR_ORDERINGS,
    channel_stats,
    cpv_order,
    open_offer_q,
    parse_optional_int,
    parse_page,
    parse_ppl_types,
    price_contains_q,
)
from .forms import BusinessForm, clean_ppl_prices
from .models import (
    BusinessAccount,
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
    SHARED_FIELDS,
    VISIBLE_OFFERS,
    channel_discoverable,
    channel_listed,
    channel_participating,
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
                or not request.user.is_active
                or not model.objects.filter(user=request.user).exists()
            ):
                return error("LOGIN_REQUIRED", 401)
            try:
                response = view(request, *args, **kwargs)
            except BillingError as exc:
                response = JsonResponse({"error": exc.code, "detail": exc.detail}, status=exc.status)
            except ValidationError as exc:
                response = JsonResponse(
                    {
                        "error": "VALIDATION_ERROR",
                        "detail": " ".join(exc.messages),
                        **(
                            {"field_errors": exc.message_dict}
                            if hasattr(exc, "message_dict")
                            else {}
                        ),
                    },
                    status=400,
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
            response["Cache-Control"] = (
                cache_control if response.status_code < 400 else "private, no-store"
            )
            return response

        return wrapped

    return decorator


def removed_feature_view(side, methods=("POST",)):
    """구 클라이언트의 상태 변경을 거부한다. 인증·CSRF는 일반 API와 같다."""

    @surface_api(side)
    @require_http_methods(methods)
    def view(request, **kwargs):
        return error("FEATURE_REMOVED", 410)

    return view


def form_instance(form):
    if not form.is_valid():
        raise ValidationError(
            {
                field: [str(message) for message in messages]
                for field, messages in form.errors.items()
            }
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
    from billing.models import PaymentOrder
    from compliance.services import business_verification_data

    from .logos import logo_url

    entry = getattr(business, "directory_entry", None)
    return {
        "advertiser_id": str(entry.pk) if entry else None,
        "description": entry.description if entry else "",
        "products": entry.products if entry else "",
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
        "legal_verification": business_verification_data(business),
        "review_note": business.review_note,
        "needs_onboarding": business.verified and business.started_at is None,
        "has_credit_history": PaymentOrder.objects.filter(wallet__business=business).exists(),
    }


@surface_api("business", authenticated=False)
@require_GET
@ensure_csrf_cookie
def business_me(request):
    from compliance.services import legal_state

    from .business_enrollment import email_is_verified, pending_business

    business = (
        BusinessAccount.objects.filter(user=request.user).first()
        if request.user.is_authenticated and request.user.is_active
        else None
    )
    preference = ContactPreference.objects.filter(user=request.user).first() if business else None
    pending = pending_business(request) if not request.user.is_authenticated else None
    return JsonResponse(
        {
            "user": {"name": request.user.first_name or "광고주 담당자"} if business else None,
            "analytics_id": (current_analytics_id(request.user) if business else None),
            "business": business_data(business) if business else None,
            "legal_state": legal_state(request.user) if business else None,
            "pending_enrollment": {
                "email": pending.login_email,
                "email_verified": email_is_verified(pending),
            }
            if pending
            else None,
            "csrf_token": get_token(request),
            "oauth_configured": kakao.configured(),
            "password_auth": True,
            "email_verified": bool(preference and preference.email_verified),
            "needs_password_setup": bool(business and not request.user.has_usable_password()),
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
    return JsonResponse({"ok": True, "unstamp_url": accounts.stamp_url("business", "remove")})


@surface_api("business")
@require_POST
@sensitive_post_parameters()
@transaction.atomic
def save_business(request):
    """승인된 광고주의 정보 변경. 새 공개 사이트는 운영 검수 전까지 보류한다."""
    require_verified_business(request.user)
    business = BusinessAccount.objects.select_for_update().get(user=request.user)
    from .logo_integrity import require_business_logo
    require_business_logo(business)
    previous = (
        business.name,
        business.website,
        business.pending_website,
        business.representative,
        business.contact_phone,
        business.contact_email,
    )
    approved_website = business.website
    data = body(request)
    business = form_instance(BusinessForm(data, instance=business))
    if business.website != approved_website:
        business.pending_website = business.website
        business.website = approved_website
    else:
        business.pending_website = ""
    business.save()
    from .directory_services import ensure_business_advertiser

    entry = ensure_business_advertiser(business)
    entry.name = business.name
    for field, limit in [("description", 300), ("products", 5000)]:
        if field in data:
            value = str(data[field]).strip()
            if len(value) > limit:
                raise ValidationError("기업 소개의 입력 길이를 확인해 주세요.")
            setattr(entry, field, value)
    entry.full_clean()
    entry.save()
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
    from .logo_integrity import require_business_logo
    require_business_logo(business)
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
    log(
        request.user,
        "광고주 확인 신청 접수" if resubmitting else "광고주 확인 신청 정보 수정",
        business=business,
    )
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
    return JsonResponse({"business": business_data(business)}, status=201 if first_request else 200)


@surface_api("business")
@require_POST
@transaction.atomic
def start_business(request):
    require_verified_business(request.user)
    business = BusinessAccount.objects.select_for_update().get(user=request.user)
    from .logo_integrity import require_business_logo
    require_business_logo(business)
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


def creator_base(channel, reputation=None):
    return {
        "channel_id": str(channel.pk),
        "listed": channel_listed(channel),
        "eligible": channel_discoverable(channel),
        "title": channel.metadata.get("title") or "재연결이 필요한 채널",
        "youtube_id": channel.youtube_id,
        **channel_stats(channel),
        "reputation": reputation if reputation is not None else creator_reputation(channel),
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
        "target_cpv": target_cpv(primary.amount, fresh_average_views(channel), share)
        if primary
        else None,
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
    """등록된 활성 회원의 공개 채널. 연결·수집 중단은 목록에서 숨기지 않는다."""
    query = (
        Channel.objects.select_related("collaboration", "user")
        .prefetch_related("collaboration__prices")
        .filter(
            user__is_active=True,
            collaboration__onboarded_at__isnull=False,
        )
        .exclude(user=user)
        .distinct()
        .order_by("-collaboration__updated_at")
    )
    return query


def price_queryset(user):
    """광고주 탐색의 후보 확정가 행. 채널 자격은 디렉터리와 같은 기준이다."""
    query = (
        CollaborationPrice.objects.select_related("profile__channel__user")
        .prefetch_related("profile__prices")
        .filter(
            profile__channel__user__is_active=True,
            profile__onboarded_at__isnull=False,
        )
        .exclude(profile__channel__user=user)
    )
    return query


def own_proposals(advertiser, channels):
    return {
        offer.channel_id: offer
        for offer in MatchOffer.objects.filter(
            open_offer_q(), advertiser=advertiser, channel__in=channels
        ).order_by("created_at")
    }


@surface_api("business")
@require_GET
def creator_directory(request):
    if settings.ADVERTISER_MONETIZATION_ENABLED:
        from .paid_discovery import directory
        return directory(request)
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
    from .directory_services import ensure_business_advertiser

    advertiser = ensure_business_advertiser(require_verified_business(request.user))
    if str(request.GET.get("hide_contacted", "")).lower() in ["1", "true"]:
        contacted = MatchOffer.objects.filter(
            open_offer_q(), advertiser__linked_business__user=request.user
        )
        query = query.exclude(profile__channel__pk__in=contacted.values("channel_id"))
    ordering = str(request.GET.get("ordering", "") or "updated").strip()
    if ordering not in CREATOR_ORDERINGS | {"target_share_desc", "target_cpv_asc"}:
        raise ValidationError("정렬 조건을 확인해 주세요.")
    ages, gender = parse_target(request.GET)
    if settings.ADVERTISER_AUDIENCE_ENABLED and ages:
        share = target_share_subquery(ages, gender, "profile__channel_id")
        from compliance.sharing import private_channels
        query = query.filter(profile__channel_id__in=private_channels(request.user, "target_metrics"))
        query = query.annotate(
            _target_share=Case(
                When(
                    profile__analytics_consent_version=CONSENT_VERSION,
                    profile__analytics_consented_at__isnull=False,
                    then=share,
                ),
                default=None,
                output_field=FloatField(),
            )
        ).annotate(
            _target_cpv=Case(
                When(
                    profile__channel__avg_views__gt=0,
                    profile__channel__avg_views_at__gt=timezone.now() - timedelta(days=30),
                    _target_share__gt=0,
                    then=F("amount")
                    * 100.0
                    / (F("profile__channel__avg_views") * F("_target_share")),
                ),
                default=None,
                output_field=FloatField(),
            )
        )
    if str(request.GET.get("hide_contacted", "")).lower() in ["1", "true"]:
        inquiries = InquiryThread.objects.filter(
            active_q(), advertiser__linked_business__user=request.user
        )
        query = query.exclude(profile__channel_id__in=inquiries.values("channel_id"))
    limit, offset = parse_page(request.GET)
    query = query.order_by("-profile__updated_at", "ppl_type", "pk")
    if ordering == "fee_asc":
        query = query.order_by("amount", "-profile__updated_at", "pk")
    elif ordering == "fee_desc":
        query = query.order_by("-amount", "-profile__updated_at", "pk")
    elif ordering == "cpv_asc":
        query = query.order_by(
            cpv_order("amount", "profile__channel__avg_views").asc(nulls_last=True),
            "-profile__updated_at",
            "pk",
        )
    elif ordering == "cpv_desc":
        query = query.order_by(
            cpv_order("amount", "profile__channel__avg_views").desc(nulls_last=True),
            "-profile__updated_at",
            "pk",
        )
    if settings.ADVERTISER_AUDIENCE_ENABLED and ages:
        if ordering == "target_share_desc":
            query = query.order_by(F("_target_share").desc(nulls_last=True), "pk")
        elif ordering == "target_cpv_asc":
            query = query.order_by(F("_target_cpv").asc(nulls_last=True), "pk")
    priced_total = query.count()
    page = list(query[offset : offset + limit])
    # 구 버전에서 조건을 삭제했던 등록자도 목록에 남긴다. 금액·유형 필터를
    # 적용한 경우에는 미등록 조건이 해당 필터를 만족한다고 간주하지 않는다.
    unpriced = creator_queryset(request.user).filter(collaboration__prices__isnull=True)
    if keyword:
        unpriced = unpriced.filter(metadata__title__icontains=keyword)
    if request.GET.get("channel_id"):
        unpriced = unpriced.filter(pk=request.GET["channel_id"])
    if str(request.GET.get("hide_contacted", "")).lower() in ["1", "true"]:
        unpriced = unpriced.exclude(pk__in=contacted.values("channel_id")).exclude(
            pk__in=inquiries.values("channel_id")
        )
    if fee_min is not None or fee_max is not None or ppl_types or ages:
        empty_total, empty_page = 0, []
    else:
        empty_total = unpriced.count()
        empty_offset = max(0, offset - priced_total)
        empty_page = (
            list(unpriced[empty_offset : empty_offset + limit - len(page)])
            if empty_total and offset + limit > priced_total
            else []
        )
    total = priced_total + empty_total
    channels = {row.profile.channel.pk: row.profile.channel for row in page}
    channels.update({channel.pk: channel for channel in empty_page})
    mine = own_proposals(advertiser, list(channels.values()))
    reputations = creator_reputation_map(list(channels.values()))
    contacts = directory_contacts(request, "business", channel_ids=list(channels))
    return JsonResponse(
        {
            "creators": [
                {
                    **creator_row(
                        row,
                        mine.get(row.profile.channel.pk),
                        reputations.get(row.profile.channel.pk),
                    ),
                    "contact_thread": contacts.get(str(row.profile.channel.pk)),
                    "target_share": getattr(row, "_target_share", None),
                    "target_cpv": getattr(row, "_target_cpv", None),
                }
                for row in page
            ]
            + [
                {
                    **creator_base(channel, reputations.get(channel.pk)),
                    "ppl_type": "",
                    "ppl_type_label": "조건 재등록 필요",
                    "price": None,
                    "avg_views": channel.avg_views,
                    "cpv": None,
                    "my_proposal": proposal_item(mine.get(channel.pk)),
                    "contact_thread": contacts.get(str(channel.pk)),
                }
                for channel in empty_page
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
    if settings.ADVERTISER_MONETIZATION_ENABLED:
        from .paid_discovery import directory
        return directory(request)
    """가격 행의 중복 없이 채널 단위로 정렬·페이지네이션한다."""
    require_verified_business(request.user)
    keyword = str(request.GET.get("keyword", "")).strip()[:120]
    fee_min = parse_optional_int(request.GET.get("fee_min"), "최소 예산")
    fee_max = parse_optional_int(request.GET.get("fee_max"), "최대 예산")
    if fee_min is not None and fee_max is not None and fee_max < fee_min:
        raise ValidationError("최대 예산은 최소 예산 이상으로 입력해 주세요.")
    ppl_types = parse_ppl_types(request.GET)
    target_ages, target_gender = parse_target(request.GET)
    from .directory_services import ensure_business_advertiser

    advertiser = ensure_business_advertiser(require_verified_business(request.user))
    ordering = str(request.GET.get("ordering", "") or "updated").strip()
    if ordering not in {
        "updated",
        "fee_asc",
        "fee_desc",
        "cpv_asc",
        "cpv_desc",
        "target_share_desc",
        "target_cpv_asc",
    }:
        raise ValidationError("정렬 조건을 확인해 주세요.")
    limit, offset = parse_page(request.GET)

    matching_prices = price_queryset(request.user).filter(
        price_contains_q("amount", fee_min, fee_max)
    )
    if ppl_types:
        matching_prices = matching_prices.filter(ppl_type__in=ppl_types)
    cheapest_price = (
        matching_prices.filter(profile__channel_id=OuterRef("pk"))
        .order_by("amount", "pk")
        .values("amount")[:1]
    )
    matching_q = Q(pk__in=matching_prices.values("profile__channel_id"))
    if not ppl_types and fee_min is None and fee_max is None:
        matching_q |= Q(collaboration__prices__isnull=True)
    query = creator_queryset(request.user).filter(matching_q)
    if keyword:
        query = query.filter(metadata__title__icontains=keyword)
    if str(request.GET.get("hide_contacted", "")).lower() in {"1", "true"}:
        contacted = MatchOffer.objects.filter(
            open_offer_q(), advertiser__linked_business__user=request.user
        )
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
        query = query.annotate(
            _target_share=Case(
                When(
                    collaboration__analytics_consent_version=CONSENT_VERSION,
                    collaboration__analytics_consented_at__isnull=False,
                    then=share_query,
                ),
                default=None,
                output_field=FloatField(),
            )
        ).annotate(
            _sort_target_cpv=Case(
                When(
                    avg_views__gt=0,
                    avg_views_at__gt=timezone.now() - timedelta(days=30),
                    _target_share__gt=0,
                    then=F("_sort_fee") * 100.0 / (F("avg_views") * F("_target_share")),
                ),
                default=None,
                output_field=FloatField(),
            )
        )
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
        query.select_related("collaboration").prefetch_related("collaboration__prices")[
            offset : offset + limit
        ]
    )
    mine = own_proposals(advertiser, page)
    reputations = creator_reputation_map(page)
    return JsonResponse(
        {
            "creators": [
                creator_channel_item(
                    channel, mine.get(channel.pk), reputations.get(channel.pk), ppl_types
                )
                for channel in page
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
            "analytics_enabled": settings.ADVERTISER_AUDIENCE_ENABLED,
        }
    )


@surface_api("business")
@require_GET
def creator_directory_detail(request, channel_id):
    if settings.ADVERTISER_MONETIZATION_ENABLED:
        from .paid_discovery import directory
        return directory(request, channel_id)
    require_verified_business(request.user)
    target_ages, target_gender = parse_target(request.GET)
    try:
        channel = creator_queryset(request.user).get(pk=channel_id)
    except (Channel.DoesNotExist, ValueError):
        raise Channel.DoesNotExist from None
    from .directory_services import ensure_business_advertiser

    advertiser = ensure_business_advertiser(require_verified_business(request.user))
    mine = own_proposals(advertiser, [channel])
    prices = sorted(
        channel.collaboration.prices.all(),
        key=lambda item: PPL_TYPE_ORDER.index(item.ppl_type),
    )
    avg = channel.avg_views
    share = None
    if audience_ready(channel, request.user, "target_metrics") and target_ages:
        slices = ChannelAudienceSlice.objects.filter(
            channel=channel,
            age_group__in=target_ages,
            collected_at__gt=timezone.now() - timedelta(days=30),
        )
        if target_gender != "all":
            slices = slices.filter(gender=target_gender)
        share = slices.aggregate(total=Sum("percentage"))["total"]
    reports = report_payloads(channel, user=request.user)
    return JsonResponse(
        {
            "creator": {
                **creator_base(channel),
                "avg_views": avg,
                "avg_views_at": channel.avg_views_at,
                "target_share": share,
                "reports": reports,
                "videos": [
                    {
                        "title": video.metadata.get("title", "영상"),
                        "youtube_id": video.youtube_id,
                        "view_count": video.metadata.get("view_count"),
                        "published_at": video.metadata.get("published_at"),
                    }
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
@sensitive_post_parameters()
@transaction.atomic
def propose_creator(request):
    from .advertiser_services import expire_pending
    from .directory_services import ensure_business_advertiser
    from .inquiries import link_open_inquiry

    business = require_verified_business(request.user)
    BusinessAccount.objects.select_for_update().get(pk=business.pk)
    advertiser = ensure_business_advertiser(business)
    advertiser = type(advertiser).objects.select_for_update().get(pk=advertiser.pk)
    data = body(request)
    channel = Channel.objects.select_for_update().get(pk=data.get("channel_id"))
    key = str(data.get("client_key", ""))
    try:
        uuid.UUID(key)
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("제안 요청 키를 확인해 주세요.") from None
    old = MatchOffer.objects.filter(channel=channel, client_key=key).first()
    if old:
        if old.advertiser_id != advertiser.pk or old.source != "BUSINESS_SOURCED":
            raise ValidationError("다른 제안에서 사용한 요청 키입니다.")
        return JsonResponse({"offer": offer_data(old, "business", request.user)})
    if channel.user_id == request.user.pk or not channel_discoverable(channel):
        raise ValidationError("협업에 참여 중인 다른 채널에만 제안할 수 있습니다.")
    expire_pending(advertiser, channel)
    old = MatchOffer.objects.filter(open_offer_q(), advertiser=advertiser, channel=channel).first()
    if old:
        return JsonResponse({"offer": offer_data(old, "business", request.user), "existing": True})
    from billing.access import require_access

    from .inquiries import active_q
    from .models import InquiryThread
    # 기존 문의에서 협업으로 이어가는 흐름은 무료다.
    if not InquiryThread.objects.filter(active_q(), advertiser=advertiser, channel=channel).exists():
        require_access(business, channel.pk)
    fee_min, fee_max = clean_fee_range(data, "proposed_fee", "제안 보수")
    code = clean_ppl_type(data)
    if not channel.collaboration.prices.filter(ppl_type=code).exists():
        raise ValidationError("채널에서 제공하는 PPL 유형을 선택해 주세요.")
    note = str(data.get("business_note", "")).strip()
    if not note or len(note) > 5000:
        raise ValidationError("제안 메시지를 1~5000자로 입력해 주세요.")
    if (
        OperationLog.objects.filter(
            actor=request.user,
            action="광고주 직접 제안 발송",
            created_at__gt=timezone.now() - timedelta(days=1),
        ).count()
        >= MAX_BUSINESS_PROPOSALS_PER_DAY
    ):
        raise ValidationError("오늘 제안 가능한 횟수를 초과했습니다.")
    now = timezone.now()
    offer = MatchOffer.objects.create(
        advertiser=advertiser,
        channel=channel,
        status="SENT",
        source="BUSINESS_SOURCED",
        proposed_fee_min=fee_min,
        proposed_fee_max=fee_max,
        ppl_type=code,
        business_note=note,
        delivered_at=now,
        expires_at=now + timedelta(days=APPLICATION_REVIEW_DAYS),
        client_key=key,
    )
    link_open_inquiry(offer)
    notify(
        channel.user,
        "creator",
        "광고주가 협업을 제안했습니다. 조건을 확인하고 응답해 주세요.",
        target=f"offer:{offer.pk}",
    )
    log(request.user, "광고주 직접 제안 발송", offer=offer)
    capture_event(
        request,
        "offer_created",
        {
            "source": offer.source,
            "advertiser_id": advertiser.pk,
            "offer_id": offer.pk,
            "ppl_type": code,
        },
    )
    return JsonResponse({"offer": offer_data(offer, "business", request.user)}, status=201)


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


def clean_application_pitch(data):
    """지원·지원 수정의 보수·유형·아이디어·일정·공유 항목을 검증한다."""
    fee = clean_exact_fee(data, "희망 보수")
    ppl_type = clean_ppl_type(data)
    idea = str(data.get("idea", "")).strip()
    schedule = str(data.get("available_schedule", "") or "").strip()
    fields = data.get("shared_fields", [])
    if (
        not idea
        or len(idea) > 5000
        or len(schedule) > 300
        or not isinstance(fields, list)
        or not set(fields).issubset(SHARED_FIELDS)
    ):
        raise ValidationError("희망 보수·유형·아이디어와 올바른 공유 항목을 입력해 주세요.")
    return fee, ppl_type, idea, schedule, fields


@surface_api("creator")
@require_GET
def collaboration(request, channel_id):
    require_verified_creator(request.user)
    channel = Channel.objects.get(pk=channel_id, user=request.user)
    profile, _ = CollaborationProfile.objects.get_or_create(channel=channel)
    prices = {item.ppl_type: item.amount for item in profile.prices.all()}
    registered = profile.onboarded_at is not None
    exposed = channel_listed(channel)
    return JsonResponse(
        {
            "profile": {
                # 구 클라이언트 호환용 파생값. 등록 후 탈퇴 전까지 공개한다.
                "available": exposed,
                "eligible": channel_discoverable(channel),
                "eligible_for_pitch": channel.status == "CONNECTED" and channel_participating(channel),
                "listed": exposed,
                "registered": registered,
                "discovery_paused_at": None,
                "prices": prices,
                "analytics_consented": profile.analytics_consent_version == current_consent_version()
                and bool(profile.analytics_consented_at),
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
    return JsonResponse({"creator": creator, "visible": channel_listed(channel)})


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
    new_analytics_consent = (
        settings.ADVERTISER_AUDIENCE_ENABLED
        and data.get("analytics_consent") is True
        and (
            profile.analytics_consent_version != current_consent_version()
            or profile.analytics_consented_at is None
        )
    )
    if new_analytics_consent:
        profile.analytics_consent_version = current_consent_version()
        profile.analytics_consented_at = timezone.now()
    if profile.onboarded_at is None:
        profile.onboarded_at = timezone.now()
    profile.save()
    if new_analytics_consent:
        if settings.ADVERTISER_MONETIZATION_ENABLED:
            from creators.discovery_metrics import invalidate
            from creators.services import enqueue
            invalidate(channel.pk)
            enqueue(channel.pk, request.user)
        snapshot = MetricSnapshot.objects.filter(
            channel=channel,
            report="demographics",
            period=90,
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
    profile = CollaborationProfile.objects.select_for_update().get(
        channel_id=channel_id, channel__user=request.user
    )
    from compliance.models import SharingGrant
    SharingGrant.objects.filter(channel_id=channel_id, revoked_at__isnull=True).update(revoked_at=timezone.now())
    profile.analytics_consent_version = ""
    profile.analytics_consented_at = None
    profile.save(
        update_fields=["analytics_consent_version", "analytics_consented_at", "updated_at"]
    )
    ChannelAudienceSlice.objects.filter(channel_id=channel_id).delete()
    from creators.discovery_metrics import invalidate
    invalidate(channel_id)
    return JsonResponse({"ok": True})


ARCHIVED_OFFER_STATUSES = {"DECLINED", "WITHDRAWN", "EXPIRED"}


def business_offer_access_q(prefix=""):
    """광고주가 볼 수 있는 공유된 제안과 보낸 직접 제안."""
    return Q(
        **{
            f"{prefix}share_consented_at__isnull": False,
            f"{prefix}status__in": VISIBLE_OFFERS | ARCHIVED_OFFER_STATUSES,
        }
    ) | Q(**{f"{prefix}source": "BUSINESS_SOURCED", f"{prefix}status__in": ["SENT", "COUNTER"]})


def get_offer(request, offer_id, side, lock=False):
    query = MatchOffer.objects.select_for_update(of=("self",)) if lock else MatchOffer.objects
    query = query.select_related("advertiser__logo", "channel__user").defer(
        "advertiser__logo__content"
    )
    if side == "business":
        require_verified_business(request.user)
        return query.get(
            Q(pk=offer_id, advertiser__linked_business__user=request.user)
            & business_offer_access_q()
        )
    return query.exclude(status="DRAFT").get(pk=offer_id, channel__user=request.user)


def room_summary(offer, user):
    """방 목록 카드에 표시할 읽지 않은 수와 마지막 메시지. 목록 조회 시 미리 가져온다."""
    if hasattr(offer, "_workspace_room"):
        return offer._workspace_room
    if "messages" not in getattr(offer, "_prefetched_objects_cache", {}):
        from .workspace_api import message_annotations
        row = MatchOffer.objects.filter(pk=offer.pk).annotate(
            **message_annotations(user, "offer")
        ).values("_preview", "_last_at", "_unread", "_has_text").get()
        return {
            "open": rooms.room_open(offer), "progress": offer.progress,
            "progress_label": offer.get_progress_display(), "unread": row["_unread"],
            "last_text": row["_preview"], "last_at": row["_last_at"],
            "has_text_message": row["_has_text"],
        }
    messages = list(offer.messages.all())
    cursor = next((item for item in offer.read_cursors.all() if item.user_id == user.pk), None)
    last_read = cursor.last_read_id if cursor else 0
    unread = sum(
        1 for message in messages if message.id > last_read and message.author_id != user.pk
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
    from .advertisers import advertiser_data, logo_url

    ctx = ctx or {}
    participating = ctx.get("participating")
    reputations = ctx.get("reputations", {})
    snapshots_map = ctx.get("snapshots")
    contacts_map = ctx.get("contacts")
    if side == "business":
        from compliance.sharing import allowed_scope_map
        scopes_map = ctx.get("private_scopes")
        if scopes_map is None:
            scopes_map = allowed_scope_map(user, [offer.channel_id])
        private_scopes = scopes_map.get(offer.channel_id, set())
    else:
        private_scopes = set()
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
        and offer.business is not None
        and offer.business.verified
    )
    # 광고주가 직접 고른 제안 대상은 공유 전에도 표시한다. 인증 데이터는 공유 후에만 연다.
    known = (
        sharing or side == "creator" or (side == "business" and offer.source == "BUSINESS_SOURCED")
    )
    metadata = offer.channel.metadata if known else {}
    reports = {}
    from billing.access import access_data, access_map, has_access
    accesses = ctx.get("accesses")
    if accesses is None and offer.business and side == "business":
        accesses = access_map(offer.business, [offer.channel_id])
    access = access_data(offer.channel_id, accesses or {}) if side == "business" else {"state": "FREE", "expires_at": None}
    metrics_allowed = side != "business" or (offer.business and (
        access["state"] in {"ACTIVE", "FREE"} if accesses is not None else has_access(offer.business, offer.channel_id)
    ))
    if (
        side == "business"
        and metrics_allowed
        and settings.ADVERTISER_AUDIENCE_ENABLED
        and offer.business is not None
        and offer.business.verified
        and participating_now
        and audience_ready(offer.channel)
        and (offer.source != "CREATOR_PITCHED" or bool(offer.shared_fields))
    ):
        reports = report_payloads(
            offer.channel,
            snapshots_map.get(offer.channel_id, []) if snapshots_map is not None else None,
            user=user,
            allowed_scopes=private_scopes,
        )
    elif side == "business" and sharing and metrics_allowed and audience_ready(offer.channel):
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
            scope = {"summary": "summary", "demographics": "audience", "countries": "countries"}.get(snapshot.report)
            if scope in private_scopes and ((snapshot.report == "summary" and "summary" in offer.shared_fields) or (
                snapshot.report in ["demographics", "countries"] and "audience" in offer.shared_fields
            )):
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
            "business": offer.business.contact_email
            or _verified_contact_email(offer.business.user, contacts_map),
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
        "advertiser": advertiser_data(offer.advertiser, side),
        "available_ppl_types": [
            price.ppl_type for price in offer.channel.collaboration.prices.all()
        ]
        if getattr(offer.channel, "collaboration", None)
        else [],
        "collaboration": {
            field: getattr(offer, field)
            for field in ["product_name", "product_url", "deliverables", "rights", "revisions"]
        },
        "delivery_status": "NEGOTIATING"
        if offer.status in ["SELECTED", "CONFIRMED"]
        else "RESPONDED"
        if offer.responded_at
        else "DELIVERED"
        if offer.delivered_at
        else "RECEIVED",
        "member_ready": bool(
            offer.business and offer.business.verified and offer.business.user.is_active
        ),
        "closed_at": offer.closed_at,
        "delivered_at": offer.delivered_at,
        "responded_at": offer.responded_at,
        "company_name": offer.advertiser.name,
        "company_logo_url": logo_url(offer.advertiser, side),
        "company_website": offer.advertiser.website,
        "channel_thumbnail": metadata.get("thumbnail"),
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
        "access": access,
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
                "advertiser__linked_business__user",
                "advertiser__logo",
                "channel__user",
                "channel__collaboration",
            )
            .defer("advertiser__logo__content")
            .prefetch_related(
                "advertiser__evidence",
                "channel__collaboration__prices",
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
                Q(advertiser__linked_business__user=request.user) & business_offer_access_q()
            )
        else:
            query = query.filter(channel__user=request.user).exclude(status="DRAFT")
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
            offer.business.user_id for offer in offers if offer.business
        }
        ctx = {
            "participating": participating_channel_ids(channels),
            "reputations": (creator_reputation_map(channels) if side == "business" else {}),
            "snapshots": {},
            "contacts": {
                preference.user_id: preference
                for preference in ContactPreference.objects.filter(user_id__in=user_ids)
            }
            if user_ids
            else {},
        }
        if side == "business":
            from billing.access import access_map
            from compliance.sharing import allowed_scope_map
            ctx["private_scopes"] = allowed_scope_map(request.user, [c.pk for c in channels])
            ctx["accesses"] = access_map(request.user.businessaccount, [c.pk for c in channels])
            for snapshot in MetricSnapshot.objects.filter(
                channel_id__in=[channel.pk for channel in channels], period__in=[28, 90]
            ):
                ctx["snapshots"].setdefault(snapshot.channel_id, []).append(snapshot)
        payload = {"offers": [offer_data(o, side, request.user, ctx) for o in offers]}
        if limit is not None:
            payload.update({"has_more": has_more, "limit": limit, "offset": offset})
        return JsonResponse(payload)

    return view


def chat_pins_view(side):
    @surface_api(side)
    @require_http_methods(["GET", "POST"])
    def view(request):
        from .inquiries import get_inquiry, visible

        require_console_access(request.user, side)
        if request.method == "GET":
            rows = list(ChatPin.objects.filter(user=request.user))
            offers = MatchOffer.objects.filter(
                pk__in=[row.offer_id for row in rows if row.offer_id]
            )
            offers = (
                offers.filter(advertiser__linked_business__user=request.user).filter(
                    business_offer_access_q()
                )
                if side == "business"
                else offers.filter(channel__user=request.user).exclude(status="DRAFT")
            )
            offer_ids = set(offers.values_list("pk", flat=True))
            inquiry_ids = set(
                visible(request.user, side).exclude(status="LINKED").values_list("pk", flat=True)
            )
            return JsonResponse(
                {
                    "pins": [
                        f"offer:{row.offer_id}" if row.offer_id else f"inquiry:{row.inquiry_id}"
                        for row in rows
                        if row.offer_id in offer_ids or row.inquiry_id in inquiry_ids
                    ]
                }
            )
        data = body(request)
        thread, pinned = data.get("thread"), data.get("pinned")
        if not isinstance(thread, str) or not isinstance(pinned, bool):
            raise ValidationError("고정할 대화를 확인해 주세요.")
        kind, _, raw_id = thread.partition(":")
        if kind not in {"offer", "inquiry"}:
            raise ValidationError("고정할 대화를 확인해 주세요.")
        target_id = parse_context_id(raw_id)
        if kind == "offer":
            target = {"offer": get_offer(request, target_id, side)}
        else:
            inquiry = get_inquiry(request, target_id, side)
            target = (
                {"offer": get_offer(request, inquiry.offer_id, side)}
                if inquiry.offer_id
                else {"inquiry": inquiry}
            )
        if pinned:
            ChatPin.objects.get_or_create(user=request.user, **target)
        else:
            ChatPin.objects.filter(user=request.user, **target).delete()
        return JsonResponse({"thread": thread, "pinned": pinned})

    return view


def offer_action_view(side):
    @surface_api(side)
    @require_POST
    @sensitive_post_parameters()
    @transaction.atomic
    def view(request, offer_id):
        from .advertiser_services import require_collaboration_member

        require_console_access(request.user, side)
        offer = get_offer(request, offer_id, side, lock=True)
        data = body(request)
        action = data.get("action")
        if action == "revoke_share":
            return error("FEATURE_REMOVED", 410)
        if offer.closed_at or (
            offer.status in ["APPLIED", "SENT", "COUNTER", "INTERESTED"]
            and offer.expires_at
            and offer.expires_at <= timezone.now()
        ):
            raise ValidationError("종료되었거나 검토 기한이 지난 제안입니다.")
        member = offer.business
        peer = offer.channel.user if side == "business" else member.user if member else None
        peer_side = "creator" if side == "business" else "business"
        label = ""
        if action in ["interested", "counter"] and side == "creator":
            if offer.status not in ["SENT", "COUNTER", "INTERESTED"]:
                raise ValidationError("응답할 수 있는 제안이 아닙니다.")
            if not channel_discoverable(offer.channel):
                raise ValidationError("채널 연결과 협업 조건을 확인해 주세요.")
            fee, code, idea, schedule, fields = clean_application_pitch(data)
            if not offer.channel.collaboration.prices.filter(ppl_type=code).exists():
                raise ValidationError("제공하는 PPL 유형을 선택해 주세요.")
            offer.creator_fee, offer.ppl_type = fee, code
            offer.idea, offer.available_schedule = idea, schedule
            offer.shared_fields, offer.share_consented_at = fields, timezone.now()
            offer.status = "INTERESTED" if action == "interested" else "COUNTER"
            label = (
                "인플루언서가 보수·조건 조율을 요청했습니다."
                if action == "counter"
                else "인플루언서가 제안에 응답했습니다."
            )
        elif action == "decline" and (
            (side == "creator" and offer.status in ["SENT", "COUNTER", "INTERESTED"])
            or (side == "business" and offer.status == "APPLIED")
        ):
            offer.status = "DECLINED"
            label = "제안 검토가 종료되었습니다."
        elif action in ["shortlist", "select"] and side == "business":
            require_collaboration_member(offer)
            expected = "APPLIED" if action == "shortlist" else "INTERESTED"
            if offer.status != expected or not channel_discoverable(offer.channel):
                raise ValidationError("제안 상태와 채널 참여 조건을 다시 확인해 주세요.")
            offer.status = "INTERESTED" if action == "shortlist" else "SELECTED"
            offer.responded_at = timezone.now()
            label = (
                "광고주가 제안을 확인했습니다. 채팅에서 조건을 협의해 주세요."
                if action == "shortlist"
                else "광고주가 최종 조건 협의를 요청했습니다."
            )
        elif action == "withdraw":
            allowed = (side == "creator" and offer.status == "APPLIED") or (
                side == "business"
                and offer.source == "BUSINESS_SOURCED"
                and offer.status in ["SENT", "COUNTER", "INTERESTED"]
            )
            if not allowed:
                raise ValidationError("검토 대기 중인 제안만 철회할 수 있습니다.")
            offer.status = "WITHDRAWN"
            label = "제안이 철회되었습니다."
        elif action == "update_application" and side == "creator":
            if offer.status != "APPLIED" or not channel_discoverable(offer.channel):
                raise ValidationError("검토 대기 중인 제안만 수정할 수 있습니다.")
            fee, code, idea, schedule, fields = clean_application_pitch(data)
            if not offer.channel.collaboration.prices.filter(ppl_type=code).exists():
                raise ValidationError("제공하는 PPL 유형을 선택해 주세요.")
            if data.get("delivery_consent") is not True:
                raise ValidationError("수정한 제안의 기업 전달에 동의해 주세요.")
            offer.creator_fee, offer.ppl_type = fee, code
            offer.idea, offer.available_schedule = idea, schedule
            offer.shared_fields, offer.share_consented_at = fields, timezone.now()
            offer.delivery_consented_at = timezone.now()
            offer.delivered_at = offer.responded_at = offer.expires_at = None
            if member and member.verified and member.user.is_active:
                offer.delivered_at = timezone.now()
                offer.expires_at = offer.delivered_at + timedelta(days=APPLICATION_REVIEW_DAYS)
            label = "인플루언서가 제안 내용을 수정했습니다."
        elif action == "propose_terms":
            require_collaboration_member(offer)
            if offer.status != "SELECTED" or not channel_discoverable(offer.channel):
                raise ValidationError("협의 중인 협업에서 조건을 제안해 주세요.")
            terms = str(data.get("final_terms", "")).strip()
            if not terms or len(terms) > 5000:
                raise ValidationError("최종 조건을 1~5000자로 입력해 주세요.")
            offer.final_terms = terms
            if "proposed_fee_min" in data or "proposed_fee_max" in data:
                offer.proposed_fee_min, offer.proposed_fee_max = clean_fee_range(
                    {
                        "proposed_fee_min": offer.proposed_fee_min,
                        "proposed_fee_max": offer.proposed_fee_max,
                        **data,
                    },
                    "proposed_fee",
                    "제안 보수",
                )
            for field, limit in [("product_name", 120), ("deliverables", 5000), ("rights", 3000)]:
                if field in data:
                    value = str(data[field]).strip()
                    if len(value) > limit:
                        raise ValidationError("협업 조건의 입력 길이를 확인해 주세요.")
                    setattr(offer, field, value)
            if "product_url" in data:
                offer.product_url = (
                    rooms.http_url(str(data["product_url"])) if data["product_url"] else ""
                )
                if len(offer.product_url) > 200:
                    raise ValidationError("제품 URL은 200자 이내로 입력해 주세요.")
            if "revisions" in data:
                revisions = data["revisions"]
                if (
                    isinstance(revisions, bool)
                    or not isinstance(revisions, int)
                    or not 0 <= revisions <= 20
                ):
                    raise ValidationError("수정 횟수는 0~20회로 입력해 주세요.")
                offer.revisions = revisions
            if "creator_fee" in data:
                offer.creator_fee = clean_exact_fee(data, "협의 보수")
            if "ppl_type" in data:
                code = clean_ppl_type(data)
                if not offer.channel.collaboration.prices.filter(ppl_type=code).exists():
                    raise ValidationError("제공하는 PPL 유형을 선택해 주세요.")
                offer.ppl_type = code
            offer.terms_version += 1
            offer.business_approved_version = offer.creator_approved_version = 0
            rooms.card(
                offer,
                request.user,
                side,
                "terms",
                f"최종 거래 조건 v{offer.terms_version}이 제안되었습니다.",
                {"terms_version": offer.terms_version},
            )
            label = "새 최종 조건을 확인해 주세요."
        elif action == "approve_terms":
            require_collaboration_member(offer)
            from compliance.services import require_business_legal, require_member_legal
            require_member_legal(request.user)
            if offer.business:
                require_business_legal(offer.business)
            if (
                offer.status != "SELECTED"
                or not offer.final_terms
                or not offer.terms_version
                or int(data.get("terms_version", -1)) != offer.terms_version
            ):
                raise ValidationError("최신 최종 조건을 다시 확인해 주세요.")
            if not channel_discoverable(offer.channel):
                raise ValidationError("채널 연결과 협업 참여 조건을 확인해 주세요.")
            setattr(
                offer,
                "business_approved_version" if side == "business" else "creator_approved_version",
                offer.terms_version,
            )
            label = "상대방이 최종 조건을 승인했습니다."
        elif action == "contact":
            require_collaboration_member(offer)
            if offer.status not in ["SELECTED", "CONFIRMED"]:
                raise ValidationError("협의 중인 협업에서 연락처를 공유해 주세요.")
            if data.get("consent") is True:
                if not channel_discoverable(offer.channel):
                    raise ValidationError("채널 연결과 협업 조건을 확인해 주세요.")
                if not ContactPreference.objects.filter(
                    user=request.user, email_verified=True
                ).exclude(email="").exists() and not (side == "business" and member.contact_email):
                    raise ValidationError("확인된 이메일이 필요합니다.")
            setattr(
                offer,
                "business_contact_consent" if side == "business" else "creator_contact_consent",
                data.get("consent") is True,
            )
            if offer.business_contact_consent and offer.creator_contact_consent:
                label = "양측 동의로 담당자 연락처가 공유됩니다."
        else:
            raise ValidationError("사용할 수 없는 제안 작업입니다.")
        offer.save()
        confirm_if_approved(offer)
        if label:
            notify(peer, peer_side, label, target=f"offer:{offer.pk}")
        log(request.user, f"{side} 제안 작업: {action}", offer=offer)
        capture_event(
            request,
            "offer_action",
            {
                "offer_id": offer.pk,
                "advertiser_id": offer.advertiser_id,
                "action": action,
                "source": offer.source,
            },
        )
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
        if is_closed_offer(offer):
            raise ValidationError("종료된 협업의 일정은 변경할 수 없습니다.")
        from .advertiser_services import require_collaboration_member

        require_collaboration_member(offer)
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
        if is_closed_offer(offer):
            raise ValidationError("종료된 협업의 일정은 변경할 수 없습니다.")
        from .advertiser_services import require_collaboration_member

        require_collaboration_member(offer)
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
            rooms.record(
                offer,
                f"협업 일정안 v{plan.version}을 {('광고주' if side == 'business' else '인플루언서')}가 확인했습니다.",
            )
            if plan.confirmed:
                rooms.record(
                    offer, f"협업 일정안 v{plan.version}의 기한이 양측 확인으로 확정되었습니다."
                )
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
                "offer": (None if (after or before or request.GET.get("include_context") == "0") else offer_data(offer, side, request.user)),
                "room": rooms.room_state(offer, request.user, side, after, before, include_context=request.GET.get("include_context") != "0"),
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
        message, created = rooms.post_message(offer, request.user, side, text, client_key, files)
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
        if progress_action in {
            "share_brief",
            "acknowledge_brief",
            "submit_work",
            "review",
            "resolve_comment",
            "report_live",
            "verify_live",
        }:
            capture_event(
                request,
                "room_workflow_completed",
                {"action": progress_action, "offer_id": offer.pk},
            )
        if progress_action in ("report_settlement", "confirm_settlement"):
            amount = Settlement.objects.filter(offer=offer).values_list("amount", flat=True).first()
            capture_event(
                request,
                "settlement_reported"
                if progress_action == "report_settlement"
                else "settlement_confirmed",
                {"amount": amount, "offer_id": offer.pk},
            )
        return JsonResponse({"room": rooms.room_state(offer, request.user, side)})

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
        response["Content-Disposition"] = content_disposition_header(True, item.filename)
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
        phrase = rooms.save_phrase(request.user, side, str(body(request).get("text", "")))
        return JsonResponse({"phrase": {"id": phrase.pk, "text": phrase.text}}, status=201)

    return view


def quick_phrase_delete_view(side):
    @surface_api(side)
    @require_POST
    def view(request, phrase_id):
        require_console_access(request.user, side)
        QuickPhrase.objects.filter(pk=phrase_id, user=request.user, surface=side).delete()
        return JsonResponse({"ok": True})

    return view


def parse_context_id(value):
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        raise ValidationError("신고 대상을 확인해 주세요.") from None


def report_target(request, side, data):
    from .advertisers import visible_advertisers
    from .inquiries import get_inquiry

    offer = None
    if data.get("offer_id"):
        offer = get_offer(request, parse_context_id(data["offer_id"]), side)
        advertiser = offer.advertiser
        reported = (
            offer.channel.user
            if side == "business"
            else offer.business.user
            if offer.business
            else None
        )
    elif data.get("inquiry_id"):
        inquiry = get_inquiry(request, parse_context_id(data["inquiry_id"]), side)
        advertiser = inquiry.advertiser
        reported = (
            inquiry.channel.user
            if side == "business"
            else advertiser.linked_business.user
            if advertiser.linked_business
            else None
        )
    elif side == "creator" and data.get("advertiser_id"):
        advertiser = visible_advertisers().get(pk=parse_context_id(data["advertiser_id"]))
        reported = advertiser.linked_business.user if advertiser.linked_business else None
    else:
        raise ValidationError("신고할 기업 또는 대화를 선택해 주세요.")
    if reported and reported.pk == request.user.pk:
        raise ValidationError("본인은 신고할 수 없습니다.")
    return offer, advertiser, reported


def report_data(item):
    return {
        "id": item.pk,
        "reason": item.reason,
        "reason_label": item.get_reason_display(),
        "status": item.status,
        "status_label": item.get_status_display(),
        "offer_id": str(item.offer_id) if item.offer_id else None,
        "advertiser_id": str(item.advertiser_id) if item.advertiser_id else None,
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
        offer, advertiser, reported = report_target(request, side, data)
        try:
            with transaction.atomic():
                report = Report.objects.create(
                    inquiry_id=data.get("inquiry_id") or None,
                    reporter=request.user,
                    reported_user=reported,
                    offer=offer,
                    advertiser=advertiser,
                    reason=reason,
                    detail=detail,
                )
        except IntegrityError:
            raise ValidationError("이미 신고한 내용입니다.") from None
        log(request.user, "협업 신고 접수", offer=offer)
        capture_event(
            request,
            "safety_report_created",
            {
                "reason": reason,
                "offer_id": offer.pk if offer else None,
                "advertiser_id": advertiser.pk,
            },
        )
        return JsonResponse({"report": report_data(report)}, status=201)

    return view


def _room_updates(offer_id, last_id, user_id, side, session_key):
    """각 조회 전에 현재 세션과 제안 접근 권한을 다시 확인한다."""
    if not session_key:
        return None
    session = import_module(settings.SESSION_ENGINE).SessionStore(session_key=session_key)
    user = get_user(SimpleNamespace(session=session))
    model = BusinessAccount if side == "business" else CreatorProfile
    if (
        not user.is_authenticated
        or user.pk != user_id
        or not model.objects.filter(user=user).exists()
    ):
        return None
    try:
        get_offer(SimpleNamespace(user=user), offer_id, side)
    except (ObjectDoesNotExist, VerificationRequired):
        return None

    # 동의 철회가 위의 권한 검사 직후 커밋돼도 메시지 조회에서 다시 제외한다.
    query = rooms.Message.objects.filter(offer_id=offer_id, id__gt=last_id)
    if side == "business":
        query = query.filter(offer__advertiser__linked_business__user_id=user_id).filter(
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
            settings.ADVERTISER_SITE_URL if side == "business" else settings.INFLUENCER_SITE_URL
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
                int(request.headers.get("Last-Event-ID") or request.GET.get("after", 0)),
            )
        except (TypeError, ValueError):
            last_id = 0

        async def stream():
            from .room_events import RoomEventChecks, room_version

            last, tick = last_id, 0
            checks = RoomEventChecks()
            deadline = time.monotonic() + 300
            session_key = request.session.session_key
            try:
                while time.monotonic() < deadline:
                    current = await sync_to_async(room_version)(offer.pk)
                    changed = current is not None and checks.version is not None and current != checks.version
                    rows = []
                    if checks.due(current, time.monotonic()):
                        rows = await sync_to_async(_room_updates)(
                            offer.pk, last, user.pk, side, session_key
                        )
                        checks.checked(current, rows, time.monotonic())
                    if rows is None:
                        break
                    if tick == 0 and not rows:
                        # 유휴 방도 헤더를 바로 보내 보조 폴링을 정상 연결 간격으로 전환한다.
                        yield ": connected\n\n"
                    if changed and not rows:
                        # 읽음·상태 변경도 권한 검사 뒤에만 브라우저 갱신을 깨운다.
                        yield "event: refresh\ndata: {}\n\n"
                    for row in rows:
                        last = row["id"]
                        yield "id: {}\ndata: {}\n\n".format(
                            row["id"], json.dumps(row, ensure_ascii=False)
                        )
                    tick += 1
                    if tick % 4 == 0:
                        yield "event: heartbeat\ndata: {}\n\n"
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
