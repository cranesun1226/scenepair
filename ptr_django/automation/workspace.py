"""광고주 중심의 수집·검수 화면. 그룹은 표시용이며 확정은 영상별이다."""

import uuid

from django import forms
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Case, CharField, Count, Max, Min, Q, Value, When
from django.db.models.functions import Cast, Coalesce, Concat, Lower, Trim
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils import timezone

from compliance.advertiser_policy import advertiser_write, require_advertiser_derivation
from matching.models import AdvertisingCandidate, CompanyDirectoryEntry

from .collection import TERMS, collector_readiness, control_job, require_manager, start_job
from .models import BrandSuggestion, CollectionJob
from .ppl_policy import POLICY_VERSION
from .services import review_brand


class StartForm(forms.Form):
    days = forms.IntegerField(label="최근 기간(일)", min_value=1, max_value=90, initial=30)
    terms = forms.MultipleChoiceField(
        label="업종",
        choices=[(t, t) for t in TERMS],
        initial=TERMS,
        widget=forms.CheckboxSelectMultiple,
    )


def workspace_view(request):
    from django.contrib import admin

    from .admin import BrandSuggestionAdmin, ReviewForm

    if not request.user.has_perm("advertiser_research.view_brandsuggestion"):
        raise PermissionDenied
    try:
        require_manager(request.user)
        can_manage = True
    except PermissionDenied:
        can_manage = False
    base = BrandSuggestion.objects.select_related(
        "candidate", "candidate__research_snapshot", "company"
    )
    queue = request.GET.get("queue", "pending")
    if queue == "confirmed":
        qs = base.filter(status="CONFIRMED")
    elif queue == "ignored":
        qs = base.filter(status="IGNORED")
    else:
        qs = base.filter(
            Q(status__in=["NEW", "NEEDS_VIDEO", "NEEDS_COMPANY"]) | Q(recheck_required=True)
        )
        if queue == "unknown":
            qs = qs.filter(brand="")
    selected = None
    if request.GET.get("candidate"):
        from django.http import Http404

        try:
            selected = get_object_or_404(base, pk=request.GET["candidate"])
        except (ValueError, ValidationError):
            raise Http404 from None
    form, start_form, error = None, StartForm(), ""
    if request.method == "POST":
        require_manager(request.user)
        action = request.POST.get("action")
        try:
            with advertiser_write():
                if action == "start":
                    start_form = StartForm(request.POST)
                    if start_form.is_valid():
                        start_job(request.user, **start_form.cleaned_data)
                        return HttpResponseRedirect(reverse("admin:advertiser_discovery"))
                elif action in {"stop", "resume"}:
                    control_job(request.user, request.POST.get("job"), action)
                    return HttpResponseRedirect(reverse("admin:advertiser_discovery"))
                elif selected and action == "add_brand":
                    require_advertiser_derivation()
                    brand = request.POST.get("new_brand", "").strip()
                    if not brand or len(brand) > 120:
                        raise ValidationError("추가할 브랜드명을 입력해 주세요.")
                    if base.filter(candidate=selected.candidate, brand__iexact=brand).exists():
                        raise ValidationError("같은 영상에 이 브랜드 후보가 이미 있습니다.")
                    extra = BrandSuggestion.objects.create(
                        candidate=selected.candidate,
                        brand=brand,
                        status="NEW",
                        fetched_at=selected.fetched_at,
                        proposed={},
                        reviewed_at=timezone.now(),
                        reviewed_by=request.user,
                    )
                    selected.candidate.status = "NEW"
                    selected.candidate.save(update_fields=["status"])
                    return HttpResponseRedirect(
                        reverse("admin:advertiser_discovery") + "?candidate=" + str(extra.pk)
                    )
                elif selected and action in {"confirm", "ignore", "pending", "enrich"}:
                    data = request.POST.copy()
                    data["candidate"] = str(selected.candidate_id)
                    data["status"] = {
                        "confirm": "CONFIRMED",
                        "ignore": "IGNORED",
                        "pending": "NEEDS_COMPANY"
                        if data.get("brand", "").strip()
                        else "NEEDS_VIDEO",
                        "enrich": selected.status,
                    }[action]
                    form = ReviewForm(data, instance=selected)
                    if form.is_valid():
                        from django.db import transaction

                        with transaction.atomic():
                            reviewed = review_brand(
                                request.user,
                                selected.pk,
                                form.cleaned_data,
                                form.cleaned_data.get("new_entry"),
                            )
                            if action == "enrich":
                                start_job(request.user, suggestion=reviewed)
                        if action in {"confirm", "ignore"}:
                            following = (
                                qs.exclude(pk=selected.pk).order_by("-fetched_at", "pk").first()
                            )
                            return HttpResponseRedirect(
                                reverse("admin:advertiser_discovery")
                                + ("?candidate=" + str(following.pk) if following else "")
                            )
                        return HttpResponseRedirect(
                            reverse("admin:advertiser_discovery") + "?candidate=" + str(selected.pk)
                        )
                else:
                    raise ValidationError("검수할 후보와 동작을 확인해 주세요.")
        except (ValidationError, ValueError, CollectionJob.DoesNotExist) as exc:
            error = (
                " ".join(exc.messages)
                if isinstance(exc, ValidationError)
                else "작업을 다시 확인해 주세요."
            )
            if selected:
                selected.refresh_from_db()
    group_key = Case(
        When(brand="", then=Cast("id", CharField())),
        default=Concat(
            Lower(Trim("brand")), Value(":"), Coalesce(Cast("company_id", CharField()), Value(""))
        ),
        output_field=CharField(),
    )
    groups = (
        qs.annotate(group_key=group_key)
        .values("group_key")
        .annotate(
            brand=Max("brand"),
            company_name=Max("company__name"),
            videos=Count("candidate", distinct=True),
            recent=Max("candidate__published_on"),
            first=Min(Cast("id", CharField())),
        )
        .order_by("-recent", "group_key")
    )
    from django.core.paginator import Paginator

    page = Paginator(groups, 30).get_page(request.GET.get("page"))
    representatives = {
        row.pk: row for row in base.filter(pk__in=[row["first"] for row in page.object_list])
    }
    for group in page.object_list:
        row = representatives[uuid.UUID(group["first"])]
        group["video_title"] = row.candidate.title
        group["channel_name"] = row.candidate.channel_name
        group["disclosure"] = row.proposed.get("evidence", {}).get("excerpt", "")
        group["company_proposal"] = row.proposed.get("company", {}).get("legal_name", "")
        missing = []
        if not row.brand:
            missing.append("브랜드")
        if row.kind != "PAID" or not row.evidence_excerpt:
            missing.append("유료 광고 근거")
        if not row.company or not row.company_verified_source or not row.company_verified_excerpt:
            missing.append("기업 확인")
        if row.recheck_required:
            missing.append("원문 재검수")
        group["missing"] = " · ".join(missing)
        group["selected"] = bool(
            selected
            and (
                selected.pk == row.pk
                or selected.brand
                and selected.brand.casefold() == row.brand.casefold()
                and selected.company_id == row.company_id
            )
        )
    if not selected and page.object_list:
        selected = representatives[uuid.UUID(page.object_list[0]["first"])]
        page.object_list[0]["selected"] = True
    details, related = {}, []
    if selected:
        if form is None:
            form = ReviewForm(instance=selected)
        form.fields["candidate"].widget = forms.HiddenInput()
        form.fields["status"].widget = forms.HiddenInput()
        helper = BrandSuggestionAdmin(BrandSuggestion, admin.site)
        details = {
            "video_link": helper.video_link(selected),
            "video_details": helper.video_details(selected),
            "sources": helper.source_summary(selected),
            "sites": helper.website_candidates(selected),
            "logo": helper.logo_preview(selected),
            "logo_source": selected.logo_source,
        }
        related = (
            base.filter(brand__iexact=selected.brand).exclude(pk=selected.pk)[:20]
            if selected.brand
            else base.filter(candidate=selected.candidate).exclude(pk=selected.pk)
        )
    confirmed_companies = (
        base.filter(status="CONFIRMED", company__isnull=False).values("company_id").distinct()
    )
    ready, readiness_reason = collector_readiness()
    jobs = list(CollectionJob.objects.all()[:5])
    for job in jobs:
        job.can_resume = job.kind != "research" or (
            job.options.get("policy_version") == POLICY_VERSION and ready
        )
        job.legacy_policy = (
            job.kind == "research" and job.options.get("policy_version") != POLICY_VERSION
        )
    context = {
        **admin.site.each_context(request),
        "title": "광고주 발굴·검수",
        "start_form": start_form,
        "form": form,
        "selected": selected,
        "details": details,
        "related": related,
        "page": page,
        "error": error,
        "queue": queue,
        "can_manage": can_manage,
        "enabled": settings.ADVERTISER_RESEARCH_ENABLED,
        "jobs": jobs,
        "collection_ready": ready,
        "readiness_reason": readiness_reason,
        "stats": {
            "videos": AdvertisingCandidate.objects.count(),
            "pending": base.filter(
                Q(status__in=["NEW", "NEEDS_VIDEO", "NEEDS_COMPANY"]) | Q(recheck_required=True)
            ).count(),
            "confirmed": confirmed_companies.count(),
            "published": CompanyDirectoryEntry.objects.filter(
                pk__in=confirmed_companies, status="PUBLISHED"
            ).count(),
        },
    }
    return TemplateResponse(request, "admin/advertiser_discovery.html", context)
