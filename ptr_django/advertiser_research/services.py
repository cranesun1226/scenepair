import uuid

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from compliance.advertiser_policy import advertiser_write, require_advertiser_derivation
from matching.directory_services import require_directory_manager
from matching.models import (
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
    OperationLog,
)

from .models import BrandSuggestion, EvidenceContext


@transaction.atomic
@advertiser_write()
def review_brand(actor, suggestion_id, values, new_company=None):
    require_directory_manager(actor)
    from django.core.exceptions import PermissionDenied

    from matching.models import AdvertisingCandidate

    if not actor.has_perm("advertiser_research.change_brandsuggestion"):
        raise PermissionDenied
    candidate_id = BrandSuggestion.objects.values_list("candidate_id", flat=True).get(
        pk=suggestion_id
    )
    candidate = AdvertisingCandidate.objects.select_for_update().get(pk=candidate_id)
    suggestion = BrandSuggestion.objects.select_for_update().get(pk=suggestion_id)
    if "expected_revision" in values and suggestion.revision != values["expected_revision"]:
        raise ValidationError("다른 검수 결과가 저장되었습니다. 화면을 새로 열어 확인해 주세요.")
    if values.get("status") == "IGNORED":
        # 제외는 정리 작업이다. 함께 전달된 파생 내용의 변경은 허용하지 않는다.
        for key, value in values.items():
            if key in {"status", "review_note", "expected_revision"}:
                continue
            if hasattr(suggestion, key) and getattr(suggestion, key) != value:
                require_advertiser_derivation()
        if new_company or values.get("apply_company_details") or values.get("adopt_logo_candidate"):
            require_advertiser_derivation()
    else:
        require_advertiser_derivation()
    previous_company_id = suggestion.company_id
    for key in [
        "brand",
        "status",
        "kind",
        "company",
        "evidence_excerpt",
        "timestamp_seconds",
        "product",
        "review_note",
        "logo_usage_confirmed",
        "research_website",
        "legal_name",
        "business_contact",
        "company_products",
        "company_verified_source",
        "company_verified_excerpt",
    ]:
        if key in values:
            setattr(suggestion, key, values[key])
    if values.get("adopt_logo_candidate"):
        if not suggestion.incoming_logo:
            raise ValidationError("사용할 수 있는 최신 로고 후보가 없습니다.")
        suggestion.logo, suggestion.logo_source = (
            suggestion.incoming_logo,
            suggestion.incoming_logo_source,
        )
        suggestion.logo_usage_confirmed = bool(values.get("logo_usage_confirmed"))
    if suggestion.status == "CONFIRMED":
        from .bundles import research_url

        if suggestion.kind != BrandSuggestion.Kind.PAID:
            raise ValidationError("유료 협찬 관계를 확인한 광고주만 확정할 수 있습니다.")
        if (
            not suggestion.company_verified_source
            or not suggestion.company_verified_excerpt.strip()
        ):
            raise ValidationError("기업 확인 공식 출처와 기업 실체 확인 내용을 입력해 주세요.")
        suggestion.company_verified_source = research_url(suggestion.company_verified_source)
        target = new_company or suggestion.company
        if not target or not target.website:
            raise ValidationError("확정 기업의 공식 사이트를 확인해 주세요.")
        research_url(target.website)
        if new_company:
            new_company.created_by = new_company.updated_by = actor
            new_company.full_clean()
            new_company.save()
            suggestion.company = new_company
        if not suggestion.company or not suggestion.evidence_excerpt.strip():
            raise ValidationError("확정 기업과 사람이 확인한 근거를 입력해 주세요.")
        if (
            suggestion.timestamp_seconds is not None
            and suggestion.timestamp_seconds > 7 * 24 * 3600
        ):
            raise ValidationError("영상 확인 시각을 확인해 주세요.")
        if not suggestion.brand.strip():
            raise ValidationError("확인한 브랜드를 입력해 주세요.")
        entry = CompanyDirectoryEntry.objects.select_for_update().get(pk=suggestion.company_id)
        if values.get("apply_company_details"):
            entry.products = suggestion.company_products
            entry.contact = suggestion.business_contact
            entry.updated_by = actor
            entry.full_clean()
            entry.save()
        suggestion.company = entry
        evidence = (
            entry.evidence.filter(candidate=candidate).first()
            or entry.evidence.filter(url=candidate.url).first()
        )
        if not evidence:
            evidence = CompanyAdvertisingEvidence(
                entry=entry, url=candidate.url, source="YOUTUBE", candidate=candidate
            )
        evidence.candidate = candidate
        evidence.checked_on = timezone.localdate()
        snapshot = getattr(candidate, "research_snapshot", None)
        if snapshot and snapshot.available and snapshot.expires_at > timezone.now():
            evidence.title, evidence.channel_name, evidence.published_on = (
                candidate.title,
                candidate.channel_name,
                candidate.published_on,
            )
        evidence.full_clean()
        evidence.save()
        EvidenceContext.objects.update_or_create(
            candidate=candidate,
            company=entry,
            defaults={
                "evidence": evidence,
                "kind": suggestion.kind,
                "product": suggestion.product,
                "excerpt": suggestion.evidence_excerpt,
                "timestamp_seconds": suggestion.timestamp_seconds,
                "reviewed_by": actor,
                "reviewed_at": timezone.now(),
                "api_metadata_expires_at": snapshot.expires_at if snapshot else None,
            },
        )
        if suggestion.logo_usage_confirmed and suggestion.logo:
            logo = suggestion.logo_source
            if not logo.get("url") or not logo.get("source_url"):
                raise ValidationError("로고 원본과 출처를 먼저 확인해 주세요.")
            CompanyDirectoryLogo.objects.update_or_create(
                entry=entry, defaults={"content": suggestion.logo, "version": uuid.uuid4()}
            )
        suggestion.recheck_required = False
        suggestion.reviewed_by, suggestion.reviewed_at = actor, timezone.now()
    elif suggestion.status == "IGNORED":
        if not suggestion.review_note.strip():
            raise ValidationError("제외 사유를 입력해 주세요.")
        suggestion.reviewed_by, suggestion.reviewed_at = actor, timezone.now()
        suggestion.recheck_required = False
    else:
        suggestion.reviewed_by, suggestion.reviewed_at = actor, timezone.now()
    suggestion.revision += 1
    suggestion.full_clean()
    suggestion.save()
    if previous_company_id and (
        suggestion.status != "CONFIRMED" or suggestion.company_id != previous_company_id
    ):
        if not candidate.brand_suggestions.filter(
            status="CONFIRMED", company_id=previous_company_id
        ).exists():
            old_context = EvidenceContext.objects.filter(
                candidate=candidate, company_id=previous_company_id
            ).first()
            if old_context:
                old_context.evidence.delete()
    pending = candidate.brand_suggestions.exclude(status__in=["CONFIRMED", "IGNORED"]).exists()
    candidate.status = (
        "NEW"
        if pending
        else (
            "REVIEWED"
            if candidate.brand_suggestions.filter(status="CONFIRMED").exists()
            else "IGNORED"
        )
    )
    candidate.save(update_fields=["status"])
    if not pending and not candidate.brand_suggestions.filter(recheck_required=True).exists():
        from .models import VideoSnapshot

        VideoSnapshot.objects.filter(candidate=candidate).update(changed=False)
    OperationLog.objects.create(
        actor=actor,
        directory_entry=suggestion.company,
        action="브랜드 조사 검수",
        reason=suggestion.review_note[:1000],
    )
    return suggestion
