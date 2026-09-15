"""인플루언서 진입점의 세션 인증 API를 제공한다."""

import base64
import hashlib
import json
import secrets
import uuid
from datetime import timedelta
from functools import wraps
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model, login, logout
from django.db import IntegrityError, transaction
from django.http import HttpResponseRedirect, JsonResponse
from django.middleware.csrf import get_token
from django.urls import path
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_GET, require_POST

from . import google
from .models import Channel, CreatorProfile, GoogleIdentity, OAuthAttempt, PendingConnection
from .services import connect_channels, enqueue, remove_channel, verified_channels


def error(code, status=400):
    response = JsonResponse({"error": code}, status=status)
    response["Cache-Control"] = "private, no-store"
    return response


def influencer_api(auth=True):
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if request.get_host().lower() != urlsplit(settings.INFLUENCER_SITE_URL).netloc.lower():
                return error("WRONG_SURFACE", 404)
            if auth and (
                not request.user.is_authenticated
                or not CreatorProfile.objects.filter(user=request.user).exists()
            ):
                return error("LOGIN_REQUIRED", 401)
            try:
                response = view(request, *args, **kwargs)
            except (ValueError, json.JSONDecodeError):
                response = error("INVALID_REQUEST")
            except Channel.DoesNotExist:
                response = error("NOT_FOUND", 404)
            except google.ProviderError as exc:
                response = error(exc.code, 429 if exc.code == "SYNC_COOLDOWN" else 400)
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
    user = request.user
    authenticated = user.is_authenticated and CreatorProfile.objects.filter(user=user).exists()
    return JsonResponse(
        {
            "user": {"name": user.first_name or "유튜버"} if authenticated else None,
            "csrf_token": get_token(request),
            "oauth_configured": google.configured(),
        }
    )


@influencer_api(auth=False)
@require_POST
@sensitive_variables()
@sensitive_post_parameters()
def start(request):
    if not google.configured():
        return error("OAUTH_NOT_CONFIGURED", 503)
    data = request.POST if request.content_type != "application/json" else body(request)
    mode = data.get("mode", "login")
    if mode not in ["login", "add", "reconnect"]:
        return error("INVALID_REQUEST")
    if mode == "login" and data.get("consent") != "yes":
        return error("CONSENT_REQUIRED")
    owner = None
    target = None
    if mode != "login":
        if (
            not request.user.is_authenticated
            or not CreatorProfile.objects.filter(user=request.user).exists()
        ):
            return error("LOGIN_REQUIRED", 401)
        owner = request.user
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
    return HttpResponseRedirect(google.authorization_url(state, challenge, nonce))


@influencer_api(auth=False)
@require_GET
@sensitive_variables()
def callback(request):
    from matching.auth import land_business_callback

    business_response = land_business_callback(request)
    if business_response is not None:
        return business_response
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
        if attempt.mode != "login" and (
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
        if attempt.mode == "login":
            with transaction.atomic():
                # 같은 subject로 동시에 가입해도 고립된 사용자를 남기지 않는다.
                existing = (
                    GoogleIdentity.objects.filter(subject=identity["sub"])
                    .select_related("user")
                    .first()
                )
                if existing:
                    user = existing.user
                else:
                    user = get_user_model().objects.create_user(
                        username="google_" + uuid.uuid4().hex,
                        first_name=str(identity.get("name", ""))[:150],
                    )
                    GoogleIdentity.objects.create(subject=identity["sub"], user=user)
                CreatorProfile.objects.get_or_create(
                    user=user, defaults={"consented_at": timezone.now()}
                )
                from matching.models import ContactPreference

                email = identity.get("email", "")
                if email:
                    ContactPreference.objects.update_or_create(
                        user=user, defaults={"email": email}
                    )
            if not user.is_active:
                return bounce("LOGIN_DISABLED")
            login(request, user)
        else:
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
    PendingConnection.objects.filter(user=request.user).delete()
    logout(request)
    return JsonResponse({"ok": True})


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
                {"youtube_id": item["id"], "title": item.get("snippet", {}).get("title", "")}
                for item in payload["items"]
            ]
        }
    )


@influencer_api()
@require_POST
@sensitive_variables()
def confirm_connection(request):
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
        connection.delete()
    return JsonResponse({"ok": True})


def serialize_channel(channel):
    return {
        "id": str(channel.pk),
        "youtube_id": channel.youtube_id,
        "status": channel.status,
        "metadata": channel.metadata,
        "metadata_at": channel.metadata_at,
        "last_synced_at": channel.last_synced_at,
    }


@influencer_api()
@require_GET
def channels(request):
    return JsonResponse(
        {
            "channels": [
                serialize_channel(c)
                for c in Channel.objects.filter(user=request.user).order_by("created_at")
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
    channel = Channel.objects.get(pk=channel_id, user=request.user)
    period = period_from(request)
    return JsonResponse(
        {
            "channel": serialize_channel(channel),
            "period": period,
            "reports": {
                s.report: {**s.payload, "collected_at": s.collected_at}
                for s in channel.snapshots.filter(
                    period=period, collected_at__gt=timezone.now() - timedelta(days=30)
                )
            },
        }
    )


@influencer_api()
@require_GET
def videos(request, channel_id):
    channel = Channel.objects.get(pk=channel_id, user=request.user)
    return JsonResponse(
        {
            "source": "YOUTUBE_DATA",
            "scope": "PUBLIC_LIFETIME",
            "videos": [
                {"youtube_id": v.youtube_id, **v.metadata, "collected_at": v.fetched_at}
                for v in channel.videos.filter(
                    fetched_at__gt=timezone.now() - timedelta(days=30)
                ).order_by("-metadata__published_at")
            ],
        }
    )


@influencer_api()
@require_POST
def sync_request(request, channel_id):
    Channel.objects.get(pk=channel_id, user=request.user)
    if not google.configured():
        return error("OAUTH_NOT_CONFIGURED", 503)
    job = enqueue(channel_id, user=request.user, manual=True)
    return JsonResponse({"job_id": str(job.pk), "status": job.status}, status=202)


@influencer_api()
@require_GET
def sync_status(request, channel_id):
    channel = Channel.objects.get(pk=channel_id, user=request.user)
    job = channel.jobs.order_by("-created_at").first()
    return JsonResponse(
        {
            "status": job.status if job else "IDLE",
            "error_code": job.error_code if job else "",
            "finished_at": job.finished_at if job else None,
        }
    )


@influencer_api()
@require_POST
def disconnect(request, channel_id):
    remove_channel(channel_id, request.user)
    return JsonResponse({"ok": True, "notice": "REVOKE_MAY_REQUIRE_RECONNECT"})


@influencer_api()
@require_POST
def delete_data(request, channel_id):
    remove_channel(channel_id, request.user, keep_placeholder=True)
    return JsonResponse({"ok": True, "notice": "REVOKE_MAY_REQUIRE_RECONNECT"})


urlpatterns = [
    path("auth/me/", me),
    path("auth/google/start/", start),
    path("auth/google/callback/", callback),
    path("auth/logout/", signout),
    path("channels/", channels),
    path("channels/connection/", pending),
    path("channels/connection/confirm/", confirm_connection),
    path("channels/<uuid:channel_id>/dashboard/", dashboard),
    path("channels/<uuid:channel_id>/videos/", videos),
    path("channels/<uuid:channel_id>/sync/", sync_request),
    path("channels/<uuid:channel_id>/sync/status/", sync_status),
    path("channels/<uuid:channel_id>/disconnect/", disconnect),
    path("channels/<uuid:channel_id>/data/delete/", delete_data),
]
