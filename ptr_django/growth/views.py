import hashlib
import json
import uuid
from datetime import timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, throttle_classes
from rest_framework.response import Response

from accounts.authentication import AdvertiserSessionAuthentication
from accounts.models import AccountProfile, IdempotencyRecord
from accounts.services.consents import has_current_consents
from accounts.services.session import authenticated_profile
from accounts.throttles import (
    ProductSubmissionAccountThrottle,
    ProductSubmissionIpThrottle,
)
from accounts.views import api_error, csrf_failure, no_store
from meta_ads.models import ExperimentMetaBinding

from .models import Experiment, Product, Recommendation, Visit
from .serializers import (
    AdvertiserProductSerializer,
    MatchSerializer,
    SubmissionSerializer,
    VisitSerializer,
)
from .validators import NEEDS, ROLES


def active_experiments():
    now = timezone.now()
    queryset = (
        Experiment.objects.filter(
            status=Experiment.Status.RUNNING,
            product__status=Product.Status.SELECTED,
            starts_at__lte=now,
        )
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now))
        .select_related("product")
    )
    owners = Q(
        product__advertiser__isnull=False,
        product__advertiser__owner_user__account_profile__status=AccountProfile.Status.ACTIVE,
    )
    return queryset.filter(owners)


def active_advertiser(request):
    profile = authenticated_profile(request)
    if not profile:
        return None, api_error("AUTH_REQUIRED", "카카오 로그인이 필요합니다.", 401)
    if profile.status != AccountProfile.Status.ACTIVE:
        codes = {
            AccountProfile.Status.PENDING_SIGNUP: "SIGNUP_REQUIRED",
            AccountProfile.Status.SUSPENDED: "ACCOUNT_SUSPENDED",
            AccountProfile.Status.REAUTH_REQUIRED: "REAUTH_REQUIRED",
            AccountProfile.Status.WITHDRAWAL_PENDING: "WITHDRAWAL_PENDING",
        }
        return None, api_error(codes.get(profile.status, "ACCOUNT_RESTRICTED"), "계정 상태를 확인해주세요.", 403)
    if not has_current_consents(request.user):
        return None, api_error("CONSENT_REQUIRED", "최신 필수 약관에 동의해주세요.", 403)
    return request.user.advertiser_account, None


@api_view(["GET"])
@throttle_classes([])
def health(request):
    Product.objects.exists()
    return Response({"status": "ok"})


@api_view(["GET"])
def options(request):
    return Response(
        {
            "roles": [{"value": k, "label": v} for k, v in ROLES],
            "needs": [{"value": k, "label": v} for k, v in NEEDS],
        }
    )


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([ProductSubmissionAccountThrottle, ProductSubmissionIpThrottle])
def submit(request):
    if rejected := csrf_failure(request):
        return rejected
    advertiser, error = active_advertiser(request)
    if error:
        return no_store(error)
    if not settings.LEGACY_AD_WORKFLOW_WRITES_ENABLED:
        return no_store(
            api_error(
                "USE_UNIFIED_AD_WORKFLOW",
                "광고 만들기 화면에서 제품과 소재를 함께 준비해주세요.",
                409,
                {"redirect_to": "/advertiser/seed/new"},
            )
        )
    serializer = SubmissionSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    try:
        key = uuid.UUID(request.headers.get("Idempotency-Key", ""))
    except ValueError:
        return no_store(api_error("IDEMPOTENCY_KEY_REQUIRED", "제품 제출 키가 필요합니다.", 400))
    canonical = json.dumps(serializer.validated_data, sort_keys=True, separators=(",", ":"))
    request_hash = hashlib.sha256(canonical.encode()).hexdigest()
    with transaction.atomic():
        record, created = IdempotencyRecord.objects.get_or_create(
            user=request.user,
            operation="product_submission",
            key=key,
            defaults={
                "request_hash": request_hash,
                "response_status": 0,
                "response_body": {},
                "expires_at": timezone.now() + timedelta(hours=24),
            },
        )
        record = IdempotencyRecord.objects.select_for_update().get(pk=record.pk)
        if not created:
            if record.request_hash != request_hash:
                return no_store(api_error("IDEMPOTENCY_CONFLICT", "같은 제출 키의 내용이 달라요.", 409))
            if record.response_status:
                return no_store(Response(record.response_body, status=record.response_status))
        product = Product.objects.create(
            advertiser=advertiser,
            receipt_enabled=False,
            **serializer.validated_data,
        )
        body = AdvertiserProductSerializer(product).data
        record.response_status = status.HTTP_201_CREATED
        record.response_body = body
        record.save(update_fields=["response_status", "response_body"])
    return no_store(Response(body, status=status.HTTP_201_CREATED))


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def advertiser_products(request):
    advertiser, error = active_advertiser(request)
    if error:
        return no_store(error)
    try:
        page = max(int(request.query_params.get("page", "1")), 1)
    except ValueError:
        return no_store(api_error("INVALID_PAGE", "페이지를 확인해주세요.", 400))
    page_size = 20
    queryset = (
        Product.objects.filter(advertiser=advertiser, seed_preparations__isnull=True)
        .prefetch_related("experiments__meta_binding")
        .order_by("-created_at", "-id")
    )
    count = queryset.count()
    start = (page - 1) * page_size
    results = AdvertiserProductSerializer(queryset[start : start + page_size], many=True).data
    return no_store(
        Response(
            {
                "count": count,
                "next": page + 1 if start + page_size < count else None,
                "previous": page - 1 if page > 1 else None,
                "results": results,
            }
        )
    )


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def advertiser_product(request, product_id):
    advertiser, error = active_advertiser(request)
    if error:
        return no_store(error)
    product = get_object_or_404(
        Product.objects.prefetch_related("experiments__meta_binding"),
        id=product_id,
        advertiser=advertiser,
    )
    preparation = product.seed_preparations.first()
    if preparation:
        return no_store(api_error(
            "USE_SEED_WORKFLOW",
            "Seed 광고 준비 화면에서 계속 진행해주세요.",
            409,
            {"redirect_to": f"/advertiser/seed/{preparation.id}"},
        ))
    return no_store(Response(AdvertiserProductSerializer(product).data))


@never_cache
@api_view(["POST"])
def visit(request):
    serializer = VisitSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    campaign = serializer.validated_data.get("campaign")
    experiment = get_object_or_404(active_experiments(), slug=campaign) if campaign else None
    tracking = serializer.validated_data.get("tracking")
    binding = None
    if experiment and tracking:
        binding = ExperimentMetaBinding.objects.filter(
            experiment=experiment, tracking_key=tracking
        ).first()
    traffic_source = (
        Visit.TrafficSource.META_LINK if binding else Visit.TrafficSource.LEGACY_OR_OTHER
    )
    event_id = serializer.validated_data.get("client_event_id")
    canonical = json.dumps(
        {"campaign": campaign or "", "tracking": str(tracking) if tracking else ""},
        sort_keys=True,
        separators=(",", ":"),
    )
    request_hash = hashlib.sha256(canonical.encode()).hexdigest()
    with transaction.atomic():
        if event_id:
            entry, created = Visit.objects.get_or_create(
                client_event_id=event_id,
                defaults={
                    "experiment": experiment,
                    "meta_binding": binding,
                    "traffic_source": traffic_source,
                    "client_request_hash": request_hash,
                },
            )
            if not created and entry.client_request_hash != request_hash:
                return Response(
                    {"error": {"code": "IDEMPOTENCY_CONFLICT", "message": "같은 방문 키의 내용이 달라요."}},
                    status=409,
                )
        else:
            entry = Visit.objects.create(
                experiment=experiment,
                meta_binding=binding,
                traffic_source=traffic_source,
                client_request_hash=request_hash,
            )
            created = True
    return Response(
        {"id": str(entry.id), "campaign_name": experiment.name if experiment else None},
        status=201 if created else 200,
    )


def result_data(recommendations):
    return [
        {
            "id": str(r.id),
            "name": r.experiment.product.name,
            "tagline": r.experiment.product.tagline,
            "category": r.experiment.product.category,
            "reason": r.reason,
            "go_url": f"/api/go/{r.id}/",
        }
        for r in recommendations
    ]


def alternative_options(experiments, role, need):
    coverage = {}
    for experiment in experiments:
        product = experiment.product
        for candidate_role in product.target_roles:
            for candidate_need in product.needs:
                if candidate_role == role and candidate_need == need:
                    continue
                coverage.setdefault((candidate_role, candidate_need), set()).add(product.id)
    role_order = {value: index for index, (value, _label) in enumerate(ROLES)}
    need_order = {value: index for index, (value, _label) in enumerate(NEEDS)}
    ranked = sorted(
        coverage.items(),
        key=lambda item: (
            0 if item[0][0] == role else 1 if item[0][1] == need else 2,
            -len(item[1]),
            role_order[item[0][0]],
            need_order[item[0][1]],
        ),
    )
    return [
        {
            "role": candidate_role,
            "role_label": dict(ROLES)[candidate_role],
            "need": candidate_need,
            "need_label": dict(NEEDS)[candidate_need],
            "count": len(products),
        }
        for (candidate_role, candidate_need), products in ranked[:3]
    ]


@never_cache
@api_view(["POST"])
def match(request):
    serializer = MatchSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    with transaction.atomic():
        entry = get_object_or_404(
            Visit.objects.select_for_update(),
            id=data["visit"],
            created_at__gte=timezone.now() - timedelta(days=1),
        )
        if entry.experiment_id and not active_experiments().filter(pk=entry.experiment_id).exists():
            return Response(
                {"detail": "이 제품 소개가 종료됐어요."},
                status=410,
            )
        if entry.answered_at:
            if entry.role != data["role"] or entry.need != data["need"]:
                return Response({"detail": "조건을 바꾸려면 다시 시작해주세요."}, status=409)
            results = result_data(
                entry.recommendations.select_related("experiment__product").filter(
                    experiment__in=active_experiments()
                )
            )
            alternatives = (
                alternative_options(active_experiments().order_by("created_at"), entry.role, entry.need)
                if not results and not entry.experiment_id
                else []
            )
            return Response({"results": results, "alternatives": alternatives})
        candidates = list(active_experiments().order_by("created_at"))
        if entry.experiment_id:
            candidates = [candidate for candidate in candidates if candidate.pk == entry.experiment_id]
        seen = set()
        matches = []
        for experiment in candidates:
            product = experiment.product
            if (
                product.id in seen
                or data["role"] not in product.target_roles
                or data["need"] not in product.needs
            ):
                continue
            seen.add(product.id)
            reason = f"{dict(ROLES)[data['role']]} · {dict(NEEDS)[data['need']]}에 맞는 제품이에요."
            matches.append(
                Recommendation.objects.create(visit=entry, experiment=experiment, reason=reason)
            )
            if len(matches) == 3:
                break
        entry.role, entry.need = data["role"], data["need"]
        entry.answered_at = timezone.now()
        entry.save(update_fields=["role", "need", "answered_at"])
    alternatives = (
        alternative_options(candidates, data["role"], data["need"])
        if not matches and not entry.experiment_id
        else []
    )
    return Response({"results": result_data(matches), "alternatives": alternatives})


@never_cache
@api_view(["GET"])
def go(request, token):
    recommendation = get_object_or_404(
        Recommendation.objects.select_related("experiment__product"),
        id=token,
        experiment__in=active_experiments(),
        visit__created_at__gte=timezone.now() - timedelta(days=1),
    )
    Recommendation.objects.filter(id=token, clicked_at__isnull=True).update(
        clicked_at=timezone.now()
    )
    exp = recommendation.experiment
    parts = urlsplit(exp.product.url)
    params = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k not in ("utm_source", "utm_medium", "utm_campaign")
    ]
    params.extend(
        [("utm_source", "porturun"), ("utm_medium", "referral"), ("utm_campaign", exp.slug)]
    )
    response = HttpResponseRedirect(
        urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(params), parts.fragment))
    )
    response["Referrer-Policy"] = "no-referrer"
    return response
