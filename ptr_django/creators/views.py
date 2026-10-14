"""인플루언서 진입점의 세션 인증 API를 제공한다."""

import base64
import hashlib
import json
import secrets
import uuid
from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.contrib.auth import logout
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Q
from django.http import HttpResponseRedirect
from django.middleware.csrf import get_token
from django.urls import path
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_GET, require_POST

from accounts import kakao
from accounts import views as accounts
from config.analytics import capture_event, current_analytics_id
from config.performance import JsonResponse
from config.surfaces import host_matches_surface

from . import google
from .models import Channel, CreatorProfile, OAuthAttempt, PendingConnection
from .services import connect_channels, verified_channels


def error(code, status=400):
    response = JsonResponse({"error": code}, status=status)
    response["Cache-Control"] = "private, no-store"
    return response


class VerificationRequired(Exception):
    """콘솔 접근에 필요한 인증(연결 채널·광고주 승인)이 없을 때 발생한다."""


def creator_verified(user):
    """인플루언서 인증 여부. 연결된 YouTube 채널이 1개 이상이면 인증이다."""
    return Channel.objects.filter(user=user, status="CONNECTED").exists()


def require_verified_creator(user):
    if not creator_verified(user):
        raise VerificationRequired


def influencer_api(auth=True):
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not host_matches_surface(request.get_host(), settings.INFLUENCER_SITE_URL):
                return error("WRONG_SURFACE", 404)
            if auth and (
                not request.user.is_authenticated
                or not request.user.is_active
                or not CreatorProfile.objects.filter(user=request.user).exists()
            ):
                return error("LOGIN_REQUIRED", 401)
            try:
                response = view(request, *args, **kwargs)
            except ValidationError as exc:
                response = JsonResponse(
                    {"error": "VALIDATION_ERROR", "detail": " ".join(exc.messages)}, status=400
                )
            except (ValueError, json.JSONDecodeError):
                response = error("INVALID_REQUEST")
            except Channel.DoesNotExist:
                response = error("NOT_FOUND", 404)
            except google.ProviderError as exc:
                response = error(exc.code, 429 if exc.code == "SYNC_COOLDOWN" else 400)
            except VerificationRequired:
                response = error("VERIFICATION_REQUIRED", 403)
            except Exception:
                # 개발 오류 화면에도 OAuth 토큰·응답 원문을 노출하지 않는다.
                response = error("INTERNAL_ERROR", 503)
            response["Cache-Control"] = "private, no-store"
            return response

        return wrapped

    return decorator


def body(request):
    data = json.loads(request.body or b"{}")
    if not isinstance(data, dict):
        raise ValueError
    return data


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def bounce(code=None, destination="/"):
    response = HttpResponseRedirect(
        settings.INFLUENCER_SITE_URL + destination + ("?notice=" + code if code else "")
    )
    response["Cache-Control"] = "no-store"
    return response


@influencer_api(auth=False)
@require_GET
@ensure_csrf_cookie
def me(request):
    from compliance.services import legal_state

    user = request.user
    authenticated = (
        user.is_authenticated
        and user.is_active
        and CreatorProfile.objects.filter(user=user).exists()
    )
    contact = {
        "email": "",
        "email_enabled": False,
        "email_verified": False,
        "email_available": False,
    }
    if authenticated:
        from matching.models import ContactPreference
        from matching.services import email_ready

        preference = ContactPreference.objects.filter(user=user).first()
        contact = {
            "email": preference.email if preference else "",
            "email_enabled": bool(preference and preference.email_enabled),
            "email_verified": bool(preference and preference.email_verified),
            "email_available": email_ready(),
        }
    verified_count = (
        Channel.objects.filter(user=user, status="CONNECTED").count() if authenticated else 0
    )
    matching_onboarded = (
        Channel.objects.filter(
            user=user,
            status="CONNECTED",
            collaboration__consented_at__isnull=False,
            collaboration__prices__isnull=False,
        ).exists()
        if authenticated
        else False
    )
    matching_setup = (
        Channel.objects.filter(
            user=user,
            status="CONNECTED",
            collaboration__onboarded_at__isnull=False,
        ).exists()
        if authenticated
        else False
    )
    from matching.discovery_summary import read_summary

    discovery_summary = read_summary(user) if authenticated and verified_count else None
    return JsonResponse(
        {
            "user": {"name": user.first_name or "인플루언서"} if authenticated else None,
            "analytics_id": (current_analytics_id(user) if authenticated else None),
            "legal_state": legal_state(user) if authenticated else None,
            "verified": verified_count > 0,
            "verified_channel_count": verified_count,
            "discovery_summary": discovery_summary,
            "matching_onboarded": matching_onboarded,
            "matching_setup": matching_setup,
            "contact": contact,
            "unified_auth": settings.UNIFIED_AUTH_ENABLED,
            "csrf_token": get_token(request),
            "oauth_configured": google.configured(),
            "kakao_configured": kakao.configured(),
        }
    )


@influencer_api()
@require_POST
@sensitive_variables()
@sensitive_post_parameters()
def start(request):
    if not google.configured():
        return error("OAUTH_NOT_CONFIGURED", 503)
    data = request.POST if request.content_type != "application/json" else body(request)
    mode = data.get("mode", "add")
    if mode not in ["add", "reconnect"]:
        return error("INVALID_REQUEST")
    from compliance.content import DOCUMENTS
    from compliance.models import LegalAcceptance
    from compliance.services import require_member_legal

    require_member_legal(request.user)
    privacy = DOCUMENTS["privacy"]
    if (
        data.get("consent") != "yes"
        or data.get("privacy_version") != privacy["version"]
        or data.get("privacy_hash") != privacy["hash"]
    ):
        raise ValidationError("채널 읽기·수집 안내와 현재 개인정보처리방침을 확인해 주세요.")
    owner = request.user
    target = None
    if mode == "reconnect":
        target = uuid.UUID(str(data.get("channel_id", "")))
        Channel.objects.get(pk=target, user=owner)
    browser = request.session.get("oauth_browser") or secrets.token_urlsafe(32)
    request.session["oauth_browser"] = browser
    state, verifier, nonce = (secrets.token_urlsafe(48) for _ in range(3))
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    OAuthAttempt.objects.create(
        state_hash=digest(state),
        browser_hash=digest(browser),
        verifier_encrypted=google.encrypt(verifier),
        nonce=nonce,
        mode=mode,
        user=owner,
        target_channel=target,
        expires_at=timezone.now() + timedelta(minutes=10),
    )
    LegalAcceptance.objects.create(
        user=owner,
        document="youtube",
        version=privacy["version"],
        content_hash=privacy["hash"],
        accepted=True,
    )
    authorization_url = google.authorization_url(state, challenge, nonce)
    if request.headers.get("Accept") == "application/json":
        return JsonResponse({"authorization_url": authorization_url})
    return HttpResponseRedirect(authorization_url)


@influencer_api(auth=False)
@require_GET
@sensitive_variables()
def callback(request):
    state = request.GET.get("state", "")
    browser = request.session.get("oauth_browser", "")
    with transaction.atomic():
        attempt = (
            OAuthAttempt.objects.select_for_update()
            .filter(state_hash=digest(state), consumed=False, expires_at__gt=timezone.now())
            .first()
        )
        if (
            not attempt
            or not browser
            or not secrets.compare_digest(attempt.browser_hash, digest(browser))
        ):
            return bounce("INVALID_OAUTH_STATE")
        if attempt.mode not in ["add", "reconnect"] or (
            not request.user.is_authenticated or request.user.pk != attempt.user_id
        ):
            return bounce("INVALID_OAUTH_STATE")
        attempt.consumed = True
        attempt.save(update_fields=["consumed"])
    if request.GET.get("error"):
        return bounce("CONSENT_CANCELLED")
    if not request.GET.get("code"):
        return bounce("INVALID_OAUTH_RESPONSE")
    try:
        tokens, identity = google.exchange_code(
            request.GET["code"], google.decrypt(attempt.verifier_encrypted), attempt.nonce
        )
        user = request.user
        scopes = set(tokens.get("scope", "").split())
        if not {google.YOUTUBE_SCOPE, google.ANALYTICS_SCOPE}.issubset(scopes):
            return bounce("PARTIAL_PERMISSION")
        if not tokens.get("access_token"):
            return bounce("INVALID_OAUTH_RESPONSE")
        items = verified_channels(tokens["access_token"])
        PendingConnection.objects.filter(user=user).delete()
        PendingConnection.objects.create(
            user=user,
            target_channel=attempt.target_channel,
            payload_encrypted=google.encrypt(
                json.dumps(
                    {
                        "tokens": {
                            key: tokens[key]
                            for key in ["access_token", "refresh_token", "expires_in", "scope"]
                            if key in tokens
                        },
                        "identity": {"sub": identity["sub"]},
                        "items": items,
                    }
                )
            ),
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        return bounce(destination="/connect")
    except IntegrityError:
        return bounce("CONNECTION_CONFLICT")
    except google.ProviderError as exc:
        return bounce(exc.code)


@influencer_api()
@require_POST
def signout(request):
    # 로그아웃하면 미확정 YouTube 채널 연결도 함께 취소된다.
    PendingConnection.objects.filter(user=request.user).delete()
    capture_event(request, "auth_logged_out")
    logout(request)
    return JsonResponse({"ok": True, "unstamp_url": accounts.stamp_url("creator", "remove")})


@influencer_api()
@require_GET
def pending(request):
    connection = PendingConnection.objects.filter(
        user=request.user, expires_at__gt=timezone.now()
    ).first()
    if not connection:
        return error("CONNECTION_EXPIRED", 410)
    payload = json.loads(google.decrypt(connection.payload_encrypted))
    return JsonResponse(
        {
            "channels": [
                {
                    "youtube_id": item["id"],
                    "title": item.get("snippet", {}).get("title", ""),
                    "thumbnail": item.get("snippet", {})
                    .get("thumbnails", {})
                    .get("default", {})
                    .get("url"),
                }
                for item in payload["items"]
            ]
        }
    )


@influencer_api()
@require_POST
@sensitive_variables()
def confirm_connection(request):
    from compliance.content import DOCUMENTS
    from compliance.services import latest_acceptance, require_member_legal

    require_member_legal(request.user)
    consent = latest_acceptance(request.user, "youtube")
    privacy = DOCUMENTS["privacy"]
    if (
        not consent
        or not consent.accepted
        or consent.version != privacy["version"]
        or consent.content_hash != privacy["hash"]
    ):
        raise ValidationError("변경된 연동 안내를 확인한 뒤 다시 연결해 주세요.")
    selected = body(request).get("channel_ids")
    if (
        not isinstance(selected, list)
        or not selected
        or any(not isinstance(item, str) for item in selected)
    ):
        return error("INVALID_REQUEST")
    with transaction.atomic():
        connection = (
            PendingConnection.objects.select_for_update()
            .filter(user=request.user, expires_at__gt=timezone.now())
            .first()
        )
        if not connection:
            return error("CONNECTION_EXPIRED", 410)
        payload = json.loads(google.decrypt(connection.payload_encrypted))
        available = {item["id"] for item in payload["items"]}
        if not set(selected).issubset(available):
            return error("INVALID_REQUEST")
        items = [item for item in payload["items"] if item["id"] in selected]
        try:
            connect_channels(
                request.user,
                payload["tokens"],
                payload["identity"],
                items,
                connection.target_channel,
            )
        except IntegrityError:
            return error("CHANNEL_CONFLICT", 409)
        # 채널 연결 확정 행위 자체가 읽기 전용 수집 동의로 처리된다.
        CreatorProfile.objects.filter(user=request.user).update(consented_at=timezone.now())
        connection.delete()
        capture_event(request, "creator_youtube_connected", {"channel_count": len(items)})
    return JsonResponse({"ok": True})


def serialize_channel(channel):
    return {
        "id": str(channel.pk),
        "youtube_id": channel.youtube_id,
        "status": channel.status,
        "metadata": channel.metadata,
        "metadata_at": channel.metadata_at,
        "last_synced_at": channel.last_synced_at,
        **(
            {"eligible_for_pitch": channel._eligible_for_pitch}
            if hasattr(channel, "_eligible_for_pitch")
            else {}
        ),
        "has_offers": getattr(channel, "_has_offers", None)
        if getattr(channel, "_has_offers", None) is not None
        else channel.match_offers.exists(),
    }


@influencer_api()
@require_GET
def channels(request):
    from matching.models import CollaborationProfile, MatchOffer

    return JsonResponse(
        {
            "channels": [
                serialize_channel(c)
                for c in Channel.objects.filter(user=request.user)
                .annotate(
                    _has_offers=Exists(MatchOffer.objects.filter(channel_id=OuterRef("pk"))),
                    _eligible_for_pitch=Exists(
                        CollaborationProfile.objects.filter(
                            channel_id=OuterRef("pk"),
                            channel__status="CONNECTED",
                            channel__user__is_active=True,
                            onboarded_at__isnull=False,
                            consented_at__isnull=False,
                            prices__isnull=False,
                        )
                    ),
                )
                .order_by("created_at")
            ]
        }
    )


def period_from(request):
    period = int(request.GET.get("period", 28))
    if period not in [28, 90, 365]:
        raise ValueError
    return period


@influencer_api()
@require_GET
def dashboard(request, channel_id):
    require_verified_creator(request.user)
    channel = Channel.objects.get(pk=channel_id, user=request.user)
    period = period_from(request)
    section = request.GET.get("section", "")
    sections = {
        "summary": ["summary", "previous_summary"],
        "overview": ["summary", "previous_summary", "daily", "top_videos", "content", "traffic"],
        "audience": ["summary", "demographics", "countries", "devices"],
    }
    if section and section not in sections:
        raise ValueError
    snapshots = channel.snapshots.filter(
        period=period, collected_at__gt=timezone.now() - timedelta(days=30)
    )
    if section:
        snapshots = snapshots.filter(report__in=sections[section])
    reports = {s.report: {**s.payload, "collected_at": s.collected_at} for s in snapshots}
    previous = reports.pop("previous_summary", None)
    summary = reports.get("summary")
    if (
        summary
        and previous
        and summary.get("status") == previous.get("status") == "AVAILABLE"
        and summary.get("rows")
        and previous.get("rows")
        and summary.get("actual_start") == summary.get("requested_start")
        and summary.get("actual_end") == previous.get("comparison_for_end")
    ):
        summary["comparison"] = {
            "start": previous["requested_start"],
            "end": previous["requested_end"],
            "row": previous["rows"][0],
        }
    if section == "overview" and "top_videos" in reports:
        reports["top_videos"]["rows"] = reports["top_videos"]["rows"][:5]
    return JsonResponse(
        {
            "channel": serialize_channel(channel),
            "period": period,
            **({"section": section} if section else {}),
            "reports": reports,
            **(
                {
                    "top_videos": [
                        {
                            "youtube_id": video.youtube_id,
                            "collected_at": video.fetched_at.isoformat(),
                            **video.metadata,
                        }
                        for video in channel.videos.filter(
                            youtube_id__in=[
                                str(row.get("video", ""))
                                for row in reports.get("top_videos", {}).get("rows", [])[:5]
                            ],
                            fetched_at__gt=timezone.now() - timedelta(days=30),
                        )
                    ]
                }
                if section == "overview"
                else {}
            ),
        }
    )


VIDEO_PAGE_SIZE = 50


@influencer_api()
@require_GET
def videos(request, channel_id):
    require_verified_creator(request.user)
    channel = Channel.objects.get(pk=channel_id, user=request.user)
    before = (request.GET.get("before") or "").strip()
    recent = channel.videos.filter(fetched_at__gt=timezone.now() - timedelta(days=30))
    if before:
        anchor = recent.filter(youtube_id=before).first()
        if anchor is None:
            raise ValueError
        published = anchor.metadata.get("published_at") or ""
        recent = recent.filter(
            Q(metadata__published_at__lt=published)
            | Q(metadata__published_at=published, youtube_id__lt=before)
        )
    rows = list(recent.order_by("-metadata__published_at", "-youtube_id")[: VIDEO_PAGE_SIZE + 1])
    return JsonResponse(
        {
            "source": "YOUTUBE_DATA",
            "scope": "PUBLIC_LIFETIME",
            "videos": [
                {"youtube_id": v.youtube_id, **v.metadata, "collected_at": v.fetched_at}
                for v in rows[:VIDEO_PAGE_SIZE]
            ],
            "has_more": len(rows) > VIDEO_PAGE_SIZE,
        }
    )


@influencer_api()
@require_GET
def sync_status(request, channel_id):
    require_verified_creator(request.user)
    channel = Channel.objects.get(pk=channel_id, user=request.user)
    job = channel.jobs.order_by("-created_at").first()
    return JsonResponse(
        {
            "status": job.status if job else "IDLE",
            "error_code": job.error_code if job else "",
            "finished_at": job.finished_at if job else None,
            "next_auto_sync_at": channel.next_sync_at,
        }
    )


@influencer_api()
@require_POST
def removed_feature(request, channel_id):
    return error("FEATURE_REMOVED", 410)


urlpatterns = [
    path("auth/me/", me),
    path("auth/youtube/start/", start),
    path("auth/google/callback/", callback),
    path("auth/logout/", signout),
    path("channels/", channels),
    path("channels/connection/", pending),
    path("channels/connection/confirm/", confirm_connection),
    path("channels/<uuid:channel_id>/dashboard/", dashboard),
    path("channels/<uuid:channel_id>/videos/", videos),
    path("channels/<uuid:channel_id>/sync/", removed_feature),
    path("channels/<uuid:channel_id>/sync/status/", sync_status),
    path("channels/<uuid:channel_id>/disconnect/", removed_feature),
    path("channels/<uuid:channel_id>/data/delete/", removed_feature),
]
