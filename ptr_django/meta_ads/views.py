import uuid
from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from rest_framework.decorators import api_view, authentication_classes, throttle_classes
from rest_framework.response import Response

from accounts.authentication import AdvertiserSessionAuthentication
from accounts.views import api_error, csrf_failure, no_store
from growth.models import Experiment
from growth.views import active_advertiser
from meta_ads.models import ExperimentMetaBinding, MetaConnection, MetaSyncJob
from meta_ads.serializers import (
    AdAccountSelectSerializer,
    BindingSerializer,
    DisconnectSerializer,
    MetaConnectSerializer,
    SyncSerializer,
)
from meta_ads.services.assets import missing_publish_permissions, refresh_page_assets
from meta_ads.services.bindings import (
    BindingError,
    bind_campaign,
    binding_payload,
    queue_daily_job,
    unbind_campaign,
)
from meta_ads.services.client import MetaClient, MetaClientError
from meta_ads.services.connections import (
    ConnectionError,
    connection_token,
    disconnect,
    select_ad_account,
)
from meta_ads.services.deletion import (
    DeletionError,
    deauthorize_subject,
    request_subject_deletion,
    verify_signed_request,
)
from meta_ads.services.deletion import (
    deletion_status as find_deletion_status,
)
from meta_ads.services.oauth import OAuthError, complete_oauth, start_oauth
from meta_ads.services.reports import ReportError, build_report, parse_period


def meta_error(code):
    errors = {
        "META_NOT_ENABLED": ("Meta 광고 성과 연결을 준비하고 있어요.", 404),
        "META_NOT_CONFIGURED": ("Meta 연결 설정을 확인하고 있어요.", 503),
        "META_REAUTH_REQUIRED": ("Meta 접근 권한을 다시 확인해주세요.", 403),
        "META_PERMISSION_MISSING": ("광고 성과 읽기 권한을 확인해주세요.", 403),
        "UNSUPPORTED_AD_ACCOUNT": ("현재 원화·한국 시간대 계정부터 지원해요.", 422),
        "AD_ACCOUNT_ALREADY_LINKED": ("이미 다른 작업 공간에서 사용하는 광고 계정이에요.", 409),
        "AD_ACCOUNT_CHANGE_NOT_ALLOWED": ("연결된 광고 계정은 묵시적으로 바꿀 수 없어요.", 409),
        "IDEMPOTENCY_CONFLICT": ("같은 요청 키의 내용이 달라요.", 409),
        "EXCLUSIVE_CONFIRMATION_REQUIRED": ("캠페인 전용 사용을 확인해주세요.", 400),
        "EXPERIMENT_NOT_BINDABLE": ("이 실험에는 캠페인을 연결할 수 없어요.", 409),
        "BINDING_CONFLICT": ("이미 다른 실험에 연결된 캠페인이에요.", 409),
        "BINDING_LOCKED": ("성과나 방문이 수집된 연결은 직접 변경할 수 없어요.", 409),
        "CAMPAIGN_DESTINATION_INCOMPATIBLE": ("제품 주소로 이동하는 캠페인은 포투런 실험에 연결할 수 없어요.", 409),
        "META_PUBLISH_NOT_ENABLED": ("Meta 광고 등록 기능을 준비하고 있어요.", 404),
        "INVALID_DATE_RANGE": ("조회 기간은 미래를 제외한 최대 90일이어야 해요.", 400),
        "META_TEMPORARILY_UNAVAILABLE": ("Meta 성과를 잠시 불러오지 못했어요.", 503),
        "SYNC_COOLDOWN": ("최근 갱신 요청을 처리하고 있어요.", 429),
    }
    message, status_code = errors.get(code, ("Meta 연결을 처리하지 못했어요.", 400))
    return no_store(api_error(code, message, status_code))


def require_meta():
    if not settings.META_ADS_ENABLED:
        return meta_error("META_NOT_ENABLED")
    return None


def account_data(account):
    return {
        "id": str(account.id),
        "name": account.name,
        "masked_external_id": f"•••• {account.external_id[-4:]}",
        "currency": account.currency,
        "timezone_name": account.timezone_name,
        "account_status": account.account_status,
        "last_success_at": account.last_success_at,
    }


@never_cache
@api_view(["GET", "DELETE"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def integration_status(request):
    advertiser, error = active_advertiser(request)
    if error:
        return no_store(error)
    if request.method == "DELETE":
        if rejected := csrf_failure(request):
            return rejected
        serializer = DisconnectSerializer(data=request.data)
        if not serializer.is_valid():
            return no_store(
                api_error("CONFIRMATION_REQUIRED", "연결 해제를 확인해주세요.", 400)
            )
        disconnect(advertiser)
        return no_store(Response(status=204))
    connection = MetaConnection.objects.filter(advertiser=advertiser).first()
    account = None
    if connection:
        account = getattr(connection, "ad_account", None)
    latest_job = connection.jobs.order_by("-created_at").first() if connection else None
    pages = connection.page_assets.filter(inaccessible_at__isnull=True) if connection else []
    missing_permissions = missing_publish_permissions(connection, pages) if connection else ["ads_management"]
    return no_store(
        Response(
            {
                "enabled": settings.META_ADS_ENABLED,
                "status": connection.status if connection else "not_connected",
                "can_read": bool(connection and "ads_read" in connection.granted_scopes),
                "can_publish": bool(
                    settings.META_PUBLISH_ENABLED and connection and not missing_permissions
                ),
                "missing_permissions": missing_permissions,
                "last_validated_at": connection.last_validated_at if connection else None,
                "expires_at": connection.expires_at if connection else None,
                "ad_account": account_data(account) if account else None,
                "affected_experiments": ExperimentMetaBinding.objects.filter(
                    campaign__ad_account__connection=connection
                ).count()
                if connection
                else 0,
                "latest_job": (
                    {"id": str(latest_job.id), "status": latest_job.status}
                    if latest_job
                    else None
                ),
            }
        )
    )


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def connect(request):
    if rejected := require_meta():
        return rejected
    if rejected := csrf_failure(request):
        return rejected
    advertiser, error = active_advertiser(request)
    if error:
        return no_store(error)
    serializer = MetaConnectSerializer(data=request.data)
    if not serializer.is_valid():
        return no_store(api_error("INVALID_REQUEST", "연결 요청을 확인해주세요.", 400, serializer.errors))
    intent = serializer.validated_data["intent"]
    if intent == "upgrade_publish" and not settings.META_PUBLISH_ENABLED:
        return meta_error("META_PUBLISH_NOT_ENABLED")
    required = [
        settings.META_APP_ID,
        settings.META_APP_SECRET,
        (
            settings.META_PUBLISH_LOGIN_CONFIG_ID
            if intent == "upgrade_publish"
            else settings.META_LOGIN_CONFIG_ID
        ),
        settings.META_GRAPH_API_VERSION,
        settings.META_TOKEN_ENCRYPTION_KEY,
    ]
    if not all(required):
        return meta_error("META_NOT_CONFIGURED")
    try:
        authorization_url = start_oauth(request, advertiser, intent)
    except OAuthError as exc:
        return meta_error(exc.code)
    return no_store(Response({"authorization_url": authorization_url}))


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def callback(request):
    destination = f"{settings.PUBLIC_SITE_URL}/advertiser/integrations/meta"
    advertiser, error = active_advertiser(request)
    if error:
        return HttpResponseRedirect(f"{settings.PUBLIC_SITE_URL}/login?return_to=/advertiser/integrations/meta", status=303)
    provider_error = request.query_params.get("error")
    if provider_error:
        return HttpResponseRedirect(f"{destination}?{urlencode({'meta': 'cancelled'})}", status=303)
    try:
        complete_oauth(
            request,
            request.query_params.get("state", ""),
            request.query_params.get("code", ""),
        )
    except (OAuthError, MetaClientError, ConnectionError) as exc:
        return HttpResponseRedirect(
            f"{destination}?{urlencode({'meta': 'error', 'code': exc.code})}",
            status=303,
        )
    return HttpResponseRedirect(f"{destination}?{urlencode({'meta': 'connected'})}", status=303)


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def ad_accounts(request):
    if rejected := require_meta():
        return rejected
    advertiser, error = active_advertiser(request)
    if error:
        return no_store(error)
    connection = get_object_or_404(MetaConnection, advertiser=advertiser)
    cursor = request.query_params.get("cursor", "")[:500]
    cache_key = f"meta-accounts:{connection.id}:{connection.generation}:{cursor}"
    cached = cache.get(cache_key)
    if cached:
        return no_store(Response(cached))
    try:
        results, next_cursor = MetaClient(connection_token(connection)).list_ad_accounts(cursor)
    except (MetaClientError, ConnectionError) as exc:
        return meta_error(exc.code)
    payload = {
        "results": [
            {
                "external_id": item.external_id,
                "masked_external_id": f"•••• {item.external_id[-4:]}",
                "name": item.name,
                "currency": item.currency,
                "timezone_name": item.timezone_name,
                "account_status": item.account_status,
                "supported": item.currency == "KRW" and item.timezone_name == "Asia/Seoul",
            }
            for item in results
        ],
        "next_cursor": next_cursor,
    }
    cache.set(cache_key, payload, 300)
    return no_store(Response(payload))


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def publish_assets(request):
    if not settings.META_PUBLISH_ENABLED:
        return meta_error("META_PUBLISH_NOT_ENABLED")
    advertiser, error = active_advertiser(request)
    if error:
        return no_store(error)
    connection = get_object_or_404(MetaConnection, advertiser=advertiser, status="connected")
    try:
        pages = refresh_page_assets(connection)
    except (MetaClientError, ConnectionError) as exc:
        return meta_error(exc.code)
    missing = missing_publish_permissions(connection, pages)
    return no_store(
        Response(
            {
                "can_publish": not missing,
                "missing_permissions": missing,
                "pages": [
                    {"id": item.external_id, "name": item.name, "tasks": item.tasks}
                    for item in pages
                    if {"ADVERTISE", "MANAGE"}.intersection(item.tasks)
                ],
                "preset_version": settings.META_PUBLISH_PRESET_VERSION,
            }
        )
    )


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def choose_ad_account(request):
    if rejected := require_meta():
        return rejected
    if rejected := csrf_failure(request):
        return rejected
    advertiser, error = active_advertiser(request)
    if error:
        return no_store(error)
    serializer = AdAccountSelectSerializer(data=request.data)
    if not serializer.is_valid():
        return no_store(api_error("INVALID_REQUEST", "광고 계정을 확인해주세요.", 400, serializer.errors))
    try:
        key = uuid.UUID(request.headers.get("Idempotency-Key", ""))
    except ValueError:
        return no_store(api_error("IDEMPOTENCY_KEY_REQUIRED", "요청 키가 필요합니다.", 400))
    try:
        account, created = select_ad_account(
            request.user,
            advertiser,
            serializer.validated_data["external_id"],
            key,
        )
    except (ConnectionError, MetaClientError) as exc:
        return meta_error(exc.code)
    return no_store(Response(account_data(account), status=201 if created else 200))


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def campaigns(request):
    advertiser, error = active_advertiser(request)
    if error:
        return no_store(error)
    connection = MetaConnection.objects.filter(advertiser=advertiser).first()
    account = getattr(connection, "ad_account", None) if connection else None
    if not account:
        return no_store(Response({"count": 0, "results": [], "loading": False}))
    try:
        page = max(int(request.query_params.get("page", "1")), 1)
    except ValueError:
        return no_store(api_error("INVALID_PAGE", "페이지를 확인해주세요.", 400))
    search = request.query_params.get("search", "")[:100]
    queryset = account.campaigns.order_by("name", "id")
    if search:
        queryset = queryset.filter(name__icontains=search)
    count = queryset.count()
    start = (page - 1) * 20
    rows = queryset[start : start + 20]
    loading = connection.jobs.filter(
        kind=MetaSyncJob.Kind.METADATA,
        status__in=[MetaSyncJob.Status.QUEUED, MetaSyncJob.Status.RUNNING, MetaSyncJob.Status.RETRY],
    ).exists()
    return no_store(
        Response(
            {
                "count": count,
                "loading": loading,
                "next": page + 1 if start + 20 < count else None,
                "results": [
                    {
                        "id": str(row.id),
                        "name": row.name,
                        "masked_external_id": f"•••• {row.external_id[-4:]}",
                        "objective": row.objective,
                        "effective_status": row.effective_status,
                        "connected_experiment_id": getattr(
                            getattr(row, "experiment_binding", None), "experiment_id", None
                        ),
                    }
                    for row in rows
                ],
            }
        )
    )


@never_cache
@api_view(["DELETE"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def disconnect_view(request):
    if rejected := csrf_failure(request):
        return rejected
    advertiser, error = active_advertiser(request)
    if error:
        return no_store(error)
    serializer = DisconnectSerializer(data=request.data)
    if not serializer.is_valid():
        return no_store(api_error("CONFIRMATION_REQUIRED", "연결 해제를 확인해주세요.", 400))
    disconnect(advertiser)
    return no_store(Response(status=204))


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def product_experiments(request, product_id):
    advertiser, error = active_advertiser(request)
    if error:
        return no_store(error)
    queryset = Experiment.objects.filter(
        product_id=product_id, product__advertiser=advertiser
    ).select_related("meta_binding__campaign")[:20]
    return no_store(
        Response(
            {
                "results": [
                    {
                        "id": row.id,
                        "name": row.name,
                        "status": row.status,
                        "status_label": row.get_status_display(),
                        "channel": row.channel,
                        "budget": str(row.budget),
                        "starts_at": row.starts_at,
                        "ends_at": row.ends_at,
                        "public_summary": row.public_summary,
                        "meta_binding": (
                            binding_payload(row.meta_binding)
                            if hasattr(row, "meta_binding")
                            else None
                        ),
                    }
                    for row in queryset
                ]
            }
        )
    )


@never_cache
@api_view(["POST", "DELETE"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def binding_view(request, experiment_id):
    if rejected := require_meta():
        return rejected
    if rejected := csrf_failure(request):
        return rejected
    advertiser, error = active_advertiser(request)
    if error:
        return no_store(error)
    try:
        if request.method == "DELETE":
            unbind_campaign(advertiser, experiment_id)
            return no_store(Response(status=204))
        serializer = BindingSerializer(data=request.data)
        if not serializer.is_valid():
            return no_store(api_error("INVALID_REQUEST", "캠페인 연결을 확인해주세요.", 400, serializer.errors))
        try:
            key = uuid.UUID(request.headers.get("Idempotency-Key", ""))
        except ValueError:
            return no_store(api_error("IDEMPOTENCY_KEY_REQUIRED", "요청 키가 필요합니다.", 400))
        binding, created = bind_campaign(
            request.user,
            advertiser,
            experiment_id,
            serializer.validated_data["campaign_id"],
            serializer.validated_data["confirm_exclusive"],
            key,
        )
    except BindingError as exc:
        if exc.code == "NOT_FOUND":
            return no_store(Response(status=404))
        return meta_error(exc.code)
    return no_store(Response(binding_payload(binding), status=201 if created else 200))


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def sync(request):
    if rejected := require_meta():
        return rejected
    if rejected := csrf_failure(request):
        return rejected
    advertiser, error = active_advertiser(request)
    if error:
        return no_store(error)
    serializer = SyncSerializer(data=request.data)
    if not serializer.is_valid():
        return no_store(api_error("INVALID_REQUEST", "실험을 확인해주세요.", 400, serializer.errors))
    binding = get_object_or_404(
        ExperimentMetaBinding.objects.select_related("campaign__ad_account__connection"),
        experiment_id=serializer.validated_data["experiment_id"],
        experiment__product__advertiser=advertiser,
    )
    latest = binding.campaign.jobs.filter(created_at__gte=timezone.now() - timedelta(minutes=5)).order_by("-created_at").first()
    if latest:
        response = meta_error("SYNC_COOLDOWN")
        response["Retry-After"] = "300"
        return response
    job = queue_daily_job(binding, slot=f"manual-{timezone.now().strftime('%Y%m%d%H%M')}")
    return no_store(Response({"job_id": str(job.id), "status": job.status}, status=202))


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def job_detail(request, job_id):
    advertiser, error = active_advertiser(request)
    if error:
        return no_store(error)
    job = get_object_or_404(MetaSyncJob, pk=job_id, connection__advertiser=advertiser)
    return no_store(
        Response(
            {
                "id": str(job.id),
                "status": job.status,
                "error_code": job.error_code,
                "attempts": job.attempts,
                "updated_at": job.completed_at or job.created_at,
            }
        )
    )


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def report(request, experiment_id):
    advertiser, error = active_advertiser(request)
    if error:
        return no_store(error)
    experiment = get_object_or_404(
        Experiment.objects.select_related("product"),
        pk=experiment_id,
        product__advertiser=advertiser,
    )
    try:
        since, until = parse_period(
            request.query_params.get("since"), request.query_params.get("until")
        )
        payload = build_report(experiment, since, until)
    except ReportError as exc:
        return meta_error(exc.code)
    return no_store(Response(payload))


@never_cache
@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@throttle_classes([])
def deauthorize(request):
    try:
        subject = verify_signed_request(request.data.get("signed_request", ""))
        deauthorize_subject(subject)
    except DeletionError as exc:
        return no_store(api_error(exc.code, "Meta 요청 서명을 확인할 수 없어요.", 400))
    return no_store(Response({"status": "accepted"}))


@never_cache
@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@throttle_classes([])
def data_deletion(request):
    try:
        subject = verify_signed_request(request.data.get("signed_request", ""))
        code = request_subject_deletion(subject)
    except DeletionError as exc:
        return no_store(api_error(exc.code, "Meta 요청 서명을 확인할 수 없어요.", 400))
    return no_store(
        Response(
            {
                "url": f"{settings.PUBLIC_SITE_URL}/meta/data-deletion/{code}",
                "confirmation_code": code,
            }
        )
    )


@never_cache
@api_view(["GET"])
@authentication_classes([])
@throttle_classes([])
def data_deletion_status(request, code):
    deletion = find_deletion_status(code)
    if not deletion:
        return no_store(Response(status=404))
    return no_store(
        Response(
            {
                "status": deletion.status,
                "requested_at": deletion.requested_at,
                "completed_at": deletion.completed_at,
            }
        )
    )
