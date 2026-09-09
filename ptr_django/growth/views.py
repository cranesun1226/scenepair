from datetime import timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import status
from rest_framework.decorators import api_view, throttle_classes
from rest_framework.response import Response

from .models import Experiment, Product, Recommendation, Visit
from .serializers import MatchSerializer, ReceiptSerializer, SubmissionSerializer, VisitSerializer
from .throttles import SubmissionThrottle
from .validators import NEEDS, ROLES


def active_experiments():
    now = timezone.now()
    return (
        Experiment.objects.filter(
            status=Experiment.Status.RUNNING,
            product__status=Product.Status.SELECTED,
            starts_at__lte=now,
        )
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now))
        .select_related("product")
    )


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
@throttle_classes([SubmissionThrottle])
def submit(request):
    serializer = SubmissionSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    # Always create a fresh private receipt. Never reveal someone else's token on duplicate URLs.
    product = Product.objects.create(**serializer.validated_data)
    return Response(
        {"receipt_token": str(product.receipt_token), **ReceiptSerializer(product).data},
        status=status.HTTP_201_CREATED,
    )


@never_cache
@api_view(["GET"])
def receipt(request, token):
    product = get_object_or_404(Product, receipt_token=token)
    return Response(ReceiptSerializer(product).data)


@never_cache
@api_view(["POST"])
def visit(request):
    serializer = VisitSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    campaign = serializer.validated_data.get("campaign")
    experiment = get_object_or_404(active_experiments(), slug=campaign) if campaign else None
    entry = Visit.objects.create(experiment=experiment)
    return Response(
        {"id": str(entry.id), "campaign_name": experiment.name if experiment else None}, status=201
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
                {"detail": "종료되었거나 일시 중지된 캠페인입니다. 일반 제품 찾기를 이용해주세요."},
                status=410,
            )
        if entry.answered_at:
            if entry.role != data["role"] or entry.need != data["need"]:
                return Response({"detail": "다른 조건으로 찾으려면 새로 시작해주세요."}, status=409)
            return Response(
                {
                    "results": result_data(
                        entry.recommendations.select_related("experiment__product").filter(
                            experiment__in=active_experiments()
                        )
                    )
                }
            )
        candidates = active_experiments().order_by("created_at")
        if entry.experiment_id:
            candidates = candidates.filter(pk=entry.experiment_id)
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
            reason = f"{dict(ROLES)[data['role']]}를 위한 {dict(NEEDS)[data['need']]} 제품으로 운영팀이 검토했어요."
            matches.append(
                Recommendation.objects.create(visit=entry, experiment=experiment, reason=reason)
            )
            if len(matches) == 3:
                break
        entry.role, entry.need = data["role"], data["need"]
        entry.answered_at = timezone.now()
        entry.save(update_fields=["role", "need", "answered_at"])
    return Response({"results": result_data(matches)})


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
