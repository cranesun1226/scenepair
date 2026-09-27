"""가입 광고주와 운영 조사 기업을 DB에서 함께 정렬·페이지 처리한다."""

from django.core.exceptions import ValidationError
from django.db.models import BigIntegerField, CharField, Exists, F, OuterRef, Q, Value
from django.db.models.functions import Cast, Coalesce
from django.http import HttpResponse, JsonResponse
from django.utils.http import quote_etag
from django.views.decorators.http import require_GET

from .discovery import company_queryset, parse_discover_params
from .models import CompanyAdvertisingEvidence, CompanyDirectoryEntry, CompanyDirectoryLogo
from .views import company_list_items, company_list_queryset, require_verified_creator, surface_api


def visible_entries():
    return (
        CompanyDirectoryEntry.objects.filter(status="PUBLISHED", linked_business__isnull=True)
        .exclude(website="")
        .filter(Exists(CompanyAdvertisingEvidence.objects.filter(entry_id=OuterRef("pk"))))
    )


def external_item(entry):
    logo = getattr(entry, "logo", None)
    evidence = [
        {
            "source": item.source,
            "source_label": item.get_source_display(),
            "url": item.url,
            "checked_on": item.checked_on.isoformat(),
        }
        for item in entry.evidence.all()
    ]
    return {
        "id": str(entry.pk),
        "name": entry.name,
        "website": entry.website,
        "description": entry.description,
        "logo_url": f"/api/matching/company-directory/{entry.pk}/logo/?v={logo.version}"
        if logo
        else None,
        "last_checked_on": max((item["checked_on"] for item in evidence), default=None),
        "evidence": evidence,
    }


@surface_api("creator")
@require_GET
def list_view(request):
    require_verified_creator(request.user)
    spec = parse_discover_params(request.GET)
    registration = request.GET.get("registration", "all")
    if registration not in {"all", "registered", "external"}:
        raise ValidationError("가입 여부 조건을 확인해 주세요.")
    registered = company_list_queryset(request, spec)
    external = visible_entries()
    if spec["keyword"]:
        external = external.filter(
            Q(name__icontains=spec["keyword"])
            | Q(website__icontains=spec["keyword"])
            | Q(description__icontains=spec["keyword"])
        )
    # 공개 캠페인 조건을 모르는 기업은 해당 조건의 검색 결과에 포함하지 않는다.
    if (
        registration == "registered"
        or request.GET.get("company_id")
        or spec["ppl_types"]
        or spec["budget_min"] is not None
        or spec["budget_max"] is not None
    ):
        external = external.none()
    if registration == "external":
        registered = registered.none()
    fields = ("row_kind", "row_id", "sort_recent", "sort_budget")
    registered_rows = (
        registered.order_by()
        .annotate(
            row_kind=Value("registered", output_field=CharField()),
            row_id=Cast("pk", CharField()),
            sort_recent=Coalesce("_last_published", "directory_registered_at"),
            sort_budget=F("_budget_max"),
        )
        .values_list(*fields)
    )
    external_rows = (
        external.order_by()
        .annotate(
            row_kind=Value("external", output_field=CharField()),
            row_id=Cast("pk", CharField()),
            sort_recent=F("published_at"),
            sort_budget=Value(None, output_field=BigIntegerField()),
        )
        .values_list(*fields)
    )
    rows = registered_rows.union(external_rows, all=True)
    ordering = [F("sort_recent").desc(nulls_last=True), "row_kind", "row_id"]
    if spec["ordering"] == "budget_desc":
        ordering.insert(0, F("sort_budget").desc(nulls_last=True))
    total = rows.count()
    page = list(rows.order_by(*ordering)[spec["offset"] : spec["offset"] + spec["limit"]])
    business_ids = [int(row[1]) for row in page if row[0] == "registered"]
    entry_ids = [row[1] for row in page if row[0] == "external"]
    businesses = list(company_queryset(request.user).filter(pk__in=business_ids))
    registered_items = {
        str(item["id"]): item for item in company_list_items(request, businesses, spec)
    }
    entries = (
        visible_entries()
        .filter(pk__in=entry_ids)
        .select_related("logo")
        .defer("logo__content")
        .prefetch_related("evidence")
    )
    external_items = {str(entry.pk): external_item(entry) for entry in entries}
    items = []
    for kind, row_id, *_ in page:
        item = (registered_items if kind == "registered" else external_items).get(row_id)
        if item is not None:
            items.append({"kind": kind, "company": item})
    return JsonResponse(
        {"items": items, "total": total, "limit": spec["limit"], "offset": spec["offset"]}
    )


@surface_api("creator", cache_control="private, no-cache")
@require_GET
def logo_view(request, entry_id):
    require_verified_creator(request.user)
    entry = visible_entries().get(pk=entry_id)
    logo = CompanyDirectoryLogo.objects.get(entry=entry)
    etag = quote_etag(str(logo.version))
    response = (
        HttpResponse(status=304)
        if request.headers.get("If-None-Match") == etag
        else HttpResponse(bytes(logo.content), content_type="image/webp")
    )
    response["ETag"] = etag
    response["X-Content-Type-Options"] = "nosniff"
    return response
