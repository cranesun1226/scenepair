import hmac
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import logout
from django.db import transaction
from django.http import HttpResponseRedirect
from django.middleware.csrf import CsrfViewMiddleware, get_token
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, throttle_classes
from rest_framework.response import Response

from growth.models import Product

from .authentication import AdvertiserSessionAuthentication
from .models import (
    AccountProfile,
    AdvertiserAccount,
    ConsentAcceptance,
    OwnershipClaim,
    SocialIdentity,
    UnlinkEvent,
)
from .serializers import OAuthStartSerializer, ProfileSerializer, SignupSerializer
from .services.auth import (
    AuthFlowError,
    begin_oauth,
    complete_oauth,
    consume_attempt,
    identity_hmac,
)
from .services.consents import current_consent_documents, has_current_consents
from .services.kakao import KakaoClient, KakaoError
from .services.ownership import OwnershipError, request_claim
from .services.session import authenticated_profile, next_path_for
from .services.withdrawal import (
    WithdrawalError,
    cancel_pending_signup,
    reconnect_account,
    request_withdrawal,
    restrict_from_unlink,
)
from .services.withdrawal import (
    withdrawal_preview as build_withdrawal_preview,
)
from .throttles import (
    OAuthCallbackIpThrottle,
    OAuthStartBrowserThrottle,
    OAuthStartIpThrottle,
    OwnershipClaimAccountThrottle,
    SignupSessionThrottle,
)


def api_error(code, message, http_status, fields=None):
    return Response(
        {
            "error": {
                "code": code,
                "message": message,
                "fields": fields or {},
                "request_id": str(uuid.uuid4()),
            }
        },
        status=http_status,
    )


def no_store(response):
    response["Cache-Control"] = "private, no-store"
    return response


def csrf_failure(request):
    raw_request = getattr(request, "_request", request)
    rejected = CsrfViewMiddleware(lambda current_request: None).process_view(
        raw_request, lambda current_request: None, (), {}
    )
    if rejected:
        return no_store(api_error("CSRF_FAILED", "보안 확인에 실패했어요. 다시 시도해주세요.", 403))
    return None


@never_cache
@api_view(["GET"])
@throttle_classes([])
def csrf(request):
    return no_store(Response({"csrf_token": get_token(request)}))


@never_cache
@api_view(["GET"])
@throttle_classes([])
def public_config(request):
    return no_store(
        Response(
            {
                "advertiser_kakao_enabled": settings.ADVERTISER_KAKAO_ENABLED,
                "meta_ads_enabled": settings.META_ADS_ENABLED,
                "ai_creative_enabled": settings.AI_CREATIVE_ENABLED,
                "meta_publish_enabled": settings.META_PUBLISH_ENABLED,
                "legacy_receipt_sunset_at": settings.LEGACY_RECEIPT_SUNSET_AT or None,
            }
        )
    )


@never_cache
@csrf_protect
@api_view(["POST"])
@throttle_classes([OAuthStartIpThrottle, OAuthStartBrowserThrottle])
def kakao_start(request):
    if rejected := csrf_failure(request):
        return rejected
    if not settings.ADVERTISER_KAKAO_ENABLED:
        return no_store(
            api_error("AUTH_NOT_AVAILABLE", "카카오 로그인을 준비하고 있어요.", status.HTTP_503_SERVICE_UNAVAILABLE)
        )
    if not all([settings.KAKAO_APP_ID, settings.KAKAO_REST_API_KEY, settings.KAKAO_CLIENT_SECRET]):
        return no_store(
            api_error("AUTH_NOT_CONFIGURED", "로그인 설정을 확인하고 있어요.", status.HTTP_503_SERVICE_UNAVAILABLE)
        )
    serializer = OAuthStartSerializer(data=request.data)
    if not serializer.is_valid():
        return no_store(api_error("INVALID_REQUEST", "요청을 확인해주세요.", 400, serializer.errors))
    try:
        authorization_url, browser_token = begin_oauth(
            request,
            serializer.validated_data["intent"],
            serializer.validated_data.get("return_to"),
        )
    except AuthFlowError as exc:
        http_status = 401 if exc.code == "AUTH_REQUIRED" else 429 if exc.code.startswith("TOO_MANY") else 400
        return no_store(api_error(exc.code, "로그인 요청을 확인해주세요.", http_status))
    response = no_store(Response({"authorization_url": authorization_url}))
    response.set_cookie(
        "ptr_oauth_browser",
        browser_token,
        max_age=600,
        httponly=True,
        secure=settings.SESSION_COOKIE_SECURE,
        samesite="Lax",
        path="/",
    )
    return response


@never_cache
@api_view(["GET"])
@throttle_classes([OAuthCallbackIpThrottle])
def kakao_callback(request):
    try:
        attempt = consume_attempt(
            request.query_params.get("state"), request.COOKIES.get("ptr_oauth_browser")
        )
    except AuthFlowError as exc:
        response = HttpResponseRedirect(exc.path)
        response.status_code = 303
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response
    if request.query_params.get("error"):
        path = "/login?reason=cancelled"
    else:
        code = request.query_params.get("code", "")
        try:
            identity = KakaoClient().identify(code)
            path = complete_oauth(request, attempt, identity.subject)
        except KakaoError:
            path = "/login?reason=provider_error"
        except AuthFlowError as exc:
            path = exc.path
    response = HttpResponseRedirect(path)
    response.status_code = 303
    response["Cache-Control"] = "no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def me(request):
    profile = authenticated_profile(request)
    if not profile:
        return no_store(Response({"authenticated": False}))
    current = has_current_consents(request.user)
    account = AdvertiserAccount.objects.filter(owner_user=request.user).first()
    authenticated_at = request.session.get("authenticated_at")
    response = {
        "authenticated": True,
        "user": {"id": str(profile.id), "display_name": profile.display_name},
        "status": profile.status,
        "advertiser_account": {"id": str(account.id)} if account else None,
        "required_consents_current": current,
        "next_path": next_path_for(profile, current),
        "session_expires_at": (
            timezone.now() + timedelta(seconds=request.session.get_expiry_age())
        ).isoformat(),
        "authenticated_at": authenticated_at,
    }
    return no_store(Response(response))


@never_cache
@api_view(["GET"])
@throttle_classes([])
def consent_documents(request):
    data = [
        {
            "id": str(document.id),
            "key": document.key,
            "version": document.version,
            "title": document.title,
            "body": document.body,
            "body_sha256": document.body_sha256,
            "effective_at": document.effective_at,
            "requires_acceptance": document.requires_acceptance,
        }
        for document in current_consent_documents()
    ]
    return no_store(Response({"documents": data}))


def _validate_current_consents(items):
    current = {document.key: document for document in current_consent_documents() if document.requires_acceptance}
    submitted = {item["key"]: item for item in items}
    if set(submitted) != set(current):
        return None
    if any(submitted[key]["version"] != document.version for key, document in current.items()):
        return None
    return current


@never_cache
@csrf_protect
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([SignupSessionThrottle])
def signup_complete(request):
    if rejected := csrf_failure(request):
        return rejected
    profile = authenticated_profile(request)
    if not profile:
        return no_store(api_error("AUTH_REQUIRED", "로그인이 필요합니다.", 401))
    serializer = SignupSerializer(data=request.data)
    if not serializer.is_valid():
        return no_store(api_error("INVALID_REQUEST", "입력 내용을 확인해주세요.", 400, serializer.errors))
    documents = _validate_current_consents(serializer.validated_data["consents"])
    if not documents:
        return no_store(api_error("CONSENT_VERSION_CHANGED", "약관이 변경됐어요. 내용을 확인해주세요.", 409))
    with transaction.atomic():
        profile = AccountProfile.objects.select_for_update().get(pk=profile.pk)
        if profile.status not in {
            AccountProfile.Status.PENDING_SIGNUP,
            AccountProfile.Status.ACTIVE,
        }:
            return no_store(api_error("ACCOUNT_RESTRICTED", "가입을 완료할 수 없는 계정입니다.", 403))
        account, _ = AdvertiserAccount.objects.get_or_create(owner_user=request.user)
        if profile.status == AccountProfile.Status.PENDING_SIGNUP:
            for document in documents.values():
                ConsentAcceptance.objects.get_or_create(
                    user=request.user,
                    document=document,
                    defaults={"source": ConsentAcceptance.Source.SIGNUP},
                )
            profile.display_name = serializer.validated_data["display_name"]
            profile.status = AccountProfile.Status.ACTIVE
            profile.signup_completed_at = timezone.now()
            profile.save(
                update_fields=["display_name", "status", "signup_completed_at", "updated_at"]
            )
    request.session.cycle_key()
    request.session["auth_version"] = profile.auth_version
    request.session["authenticated_at"] = timezone.now().isoformat()
    request.session["last_seen_at"] = timezone.now().isoformat()
    request.session.set_expiry(2_592_000)
    return no_store(
        Response(
            {"account_id": str(account.id), "next_path": request.session.get("next_path", "/advertiser")}
        )
    )


@never_cache
@csrf_protect
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def accept_consents(request):
    if rejected := csrf_failure(request):
        return rejected
    profile = authenticated_profile(request)
    if not profile or profile.status != AccountProfile.Status.ACTIVE:
        return no_store(api_error("AUTH_REQUIRED", "로그인이 필요합니다.", 401))
    serializer = SignupSerializer(data={"display_name": profile.display_name, "consents": request.data.get("consents")})
    if not serializer.is_valid():
        return no_store(api_error("INVALID_REQUEST", "동의 내용을 확인해주세요.", 400, serializer.errors))
    documents = _validate_current_consents(serializer.validated_data["consents"])
    if not documents:
        return no_store(api_error("CONSENT_VERSION_CHANGED", "약관이 변경됐어요. 내용을 확인해주세요.", 409))
    for document in documents.values():
        ConsentAcceptance.objects.get_or_create(
            user=request.user,
            document=document,
            defaults={"source": ConsentAcceptance.Source.RENEWAL},
        )
    return no_store(Response({"required_consents_current": True, "next_path": request.session.get("next_path", "/advertiser")}))


@never_cache
@csrf_protect
@api_view(["PATCH"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def profile(request):
    if rejected := csrf_failure(request):
        return rejected
    account_profile = authenticated_profile(request)
    if not account_profile or account_profile.status != AccountProfile.Status.ACTIVE:
        return no_store(api_error("AUTH_REQUIRED", "로그인이 필요합니다.", 401))
    serializer = ProfileSerializer(data=request.data)
    if not serializer.is_valid():
        return no_store(api_error("INVALID_REQUEST", "입력 내용을 확인해주세요.", 400, serializer.errors))
    account_profile.display_name = serializer.validated_data["display_name"]
    account_profile.save(update_fields=["display_name", "updated_at"])
    return no_store(Response({"display_name": account_profile.display_name}))


@never_cache
@csrf_protect
@api_view(["POST"])
@throttle_classes([])
def logout_view(request):
    if rejected := csrf_failure(request):
        return rejected
    logout(request)
    response = Response(status=204)
    response.delete_cookie("ptr_oauth_browser", path="/")
    return no_store(response)


@never_cache
@csrf_protect
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def logout_all(request):
    if rejected := csrf_failure(request):
        return rejected
    profile = authenticated_profile(request)
    if profile:
        AccountProfile.objects.filter(pk=profile.pk).update(auth_version=profile.auth_version + 1)
    logout(request)
    response = Response(status=204)
    response.delete_cookie("ptr_oauth_browser", path="/")
    return no_store(response)


@never_cache
@csrf_protect
@api_view(["DELETE"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def signup_cancel(request):
    if rejected := csrf_failure(request):
        return rejected
    if not authenticated_profile(request):
        return no_store(api_error("AUTH_REQUIRED", "로그인이 필요합니다.", 401))
    try:
        cancel_pending_signup(request)
    except WithdrawalError as exc:
        return no_store(api_error(exc.code, "가입을 취소할 수 없는 상태입니다.", 409))
    return no_store(Response({"status": "WITHDRAWAL_PENDING"}, status=202))


@never_cache
@csrf_protect
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def reconnect(request):
    if rejected := csrf_failure(request):
        return rejected
    if not authenticated_profile(request):
        return no_store(api_error("AUTH_REQUIRED", "로그인이 필요합니다.", 401))
    if request.data.get("confirm") is not True:
        return no_store(api_error("CONFIRM_REQUIRED", "재연결을 확인해주세요.", 400))
    try:
        next_path = reconnect_account(request)
    except WithdrawalError as exc:
        return no_store(api_error(exc.code, "카카오 인증을 다시 진행해주세요.", 409))
    return no_store(Response({"next_path": next_path}))


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def withdrawal_preview(request):
    if not authenticated_profile(request):
        return no_store(api_error("AUTH_REQUIRED", "로그인이 필요합니다.", 401))
    return no_store(Response(build_withdrawal_preview(request.user)))


@never_cache
@csrf_protect
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def withdraw(request):
    if rejected := csrf_failure(request):
        return rejected
    if not authenticated_profile(request):
        return no_store(api_error("AUTH_REQUIRED", "로그인이 필요합니다.", 401))
    if request.data.get("confirm") is not True:
        return no_store(api_error("CONFIRM_REQUIRED", "탈퇴 진행 여부를 확인해주세요.", 400))
    try:
        idempotency_key = uuid.UUID(request.headers.get("Idempotency-Key", ""))
    except ValueError:
        return no_store(api_error("IDEMPOTENCY_KEY_REQUIRED", "탈퇴 요청 키가 필요합니다.", 400))
    try:
        request_withdrawal(
            request, request.data.get("retention_notice_version"), idempotency_key
        )
    except WithdrawalError as exc:
        message = (
            "진행 중인 광고를 먼저 중지해주세요."
            if exc.code == "RUNNING_EXPERIMENT"
            else "탈퇴 조건을 다시 확인해주세요."
        )
        return no_store(api_error(exc.code, message, 409))
    return no_store(Response({"status": "WITHDRAWAL_PENDING"}, status=202))


@never_cache
@csrf_protect
@api_view(["POST", "GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([OwnershipClaimAccountThrottle])
def ownership_claims(request):
    if request.method == "POST" and (rejected := csrf_failure(request)):
        return rejected
    account_profile = authenticated_profile(request)
    if (
        not account_profile
        or account_profile.status != AccountProfile.Status.ACTIVE
        or not has_current_consents(request.user)
    ):
        return no_store(api_error("AUTH_REQUIRED", "광고주 로그인이 필요합니다.", 401))
    account = request.user.advertiser_account
    if request.method == "GET":
        claims = OwnershipClaim.objects.filter(claimant=account)[:20]
        return no_store(
            Response(
                {
                    "results": [
                        {
                            "id": str(claim.id),
                            "status": claim.status,
                            "created_at": claim.created_at,
                        }
                        for claim in claims
                    ]
                }
            )
        )
    from growth.views import legacy_receipts_available

    if not legacy_receipts_available():
        return no_store(api_error("CLAIM_UNAVAILABLE", "관리 신청 기간이 끝났습니다.", 409))
    try:
        token = uuid.UUID(str(request.data.get("receipt_token", "")))
    except ValueError:
        return no_store(api_error("INVALID_RECEIPT_TOKEN", "접수 링크를 확인해주세요.", 400))
    product = Product.objects.filter(
        receipt_token=token,
        advertiser__isnull=True,
        receipt_enabled=True,
    ).first()
    if not product:
        return no_store(api_error("CLAIM_UNAVAILABLE", "관리 신청을 할 수 없는 접수입니다.", 409))
    try:
        claim = request_claim(product.id, account)
    except OwnershipError:
        return no_store(api_error("CLAIM_UNAVAILABLE", "이미 확인 중인 접수입니다.", 409))
    return no_store(
        Response({"claim_id": str(claim.id), "status": claim.status}, status=202)
    )


@never_cache
@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@throttle_classes([])
def kakao_unlink_webhook(request):
    expected = f"KakaoAK {settings.KAKAO_WEBHOOK_ADMIN_KEY}"
    provided = request.headers.get("Authorization", "")
    if not settings.KAKAO_WEBHOOK_ADMIN_KEY or not hmac.compare_digest(provided, expected):
        return no_store(api_error("WEBHOOK_UNAUTHORIZED", "인증되지 않은 요청입니다.", 401))
    app_id = str(request.data.get("app_id", ""))
    subject = str(request.data.get("user_id", ""))
    referrer_type = str(request.data.get("referrer_type", ""))[:40]
    if app_id != str(settings.KAKAO_APP_ID):
        return no_store(api_error("WEBHOOK_APP_MISMATCH", "앱 정보가 일치하지 않습니다.", 403))
    if not subject.isdecimal() or int(subject) <= 0 or not referrer_type:
        return no_store(api_error("WEBHOOK_INVALID_PAYLOAD", "요청 형식을 확인해주세요.", 400))
    with transaction.atomic():
        event = UnlinkEvent.objects.create(
            app_id=app_id,
            subject=identity_hmac(subject),
            referrer_type=referrer_type,
        )
        identity = SocialIdentity.objects.select_for_update().filter(
            provider=SocialIdentity.Provider.KAKAO,
            provider_app_id=app_id,
            provider_subject=subject,
        ).first()
        result = restrict_from_unlink(identity, referrer_type) if identity else "IDENTITY_NOT_FOUND"
        event.processed_at = timezone.now()
        event.result_code = result
        event.save(update_fields=["processed_at", "result_code"])
    return no_store(Response({"status": "ok"}))
