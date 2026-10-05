"""Manual, independent official-source intake. No fetch, API, signup or publication."""

import copy
import hashlib
import json
import unicodedata
import uuid
from datetime import date, timedelta
from urllib.parse import urlsplit

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.db.models import F
from django.utils import timezone

from compliance.advertiser_policy import (
    advertiser_write,
    api_derived_entry,
    require_advertiser_derivation,
)
from matching.directory_services import require_directory_manager
from matching.directory_validation import normalized_url
from matching.logos import normalize_logo
from matching.models import (
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    CompanyLogoCandidate,
    OperationLog,
)

from .bundles import research_url
from .models import OfficialSourceCandidate, OfficialSourceReview

FIELDS = ("legal_name", "website", "description", "products")
KINDS = {
    "CAMPAIGN": "브랜드 공식 캠페인",
    "SPONSORSHIP": "브랜드 공식 후원",
    "CREATOR_RECRUITMENT": "브랜드 공식 크리에이터 모집",
    "BUSINESS_PROFILE": "공식 기업 정보",
}


def text_only(payload):
    return payload.get("publication_mode", "WITH_LOGO") == "TEXT_ONLY"


def logo_review_basis(payload, review_id):
    """Bind the separate logo approval to this immutable factual-source review."""
    basis = payload["logo"].get("rights_basis") or ""
    if payload["campaign"]["kind"] == "BUSINESS_PROFILE" and not text_only(payload):
        return f"{basis}\n공식 사실형 로고 승인: {review_id}"
    return basis


def fingerprint(payload, logo=None):
    value = {"payload": payload, "logo_sha256": hashlib.sha256(bytes(logo or b"")).hexdigest()}
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def identity(payload):
    def key(value):
        return " ".join(unicodedata.normalize("NFKC", value).casefold().split())

    return key(payload["brand"]), key(payload["fields"].get("legal_name", {}).get("value") or "")


def source_url(value):
    value = research_url(value)
    host = urlsplit(value).hostname.lower().rstrip(".")
    # This path cannot launder video-platform/API-derived records as official material.
    if host == "youtu.be" or host.endswith(
        ("youtube.com", "youtube-nocookie.com", "googleapis.com", "googlevideo.com")
    ):
        raise ValidationError("영상/API 출처는 기존 조사 경로에서 검수해 주세요.")
    return value


def validate_payload(payload):
    try:
        if not isinstance(payload, dict) or payload["version"] != 1:
            raise ValueError
        uuid.UUID(payload["candidate_id"])
        if not isinstance(payload["brand"], str) or not 0 < len(payload["brand"].strip()) <= 120:
            raise ValueError
        provenance = payload["provenance"]
        if (
            provenance["origin"] != "BRAND_OWNED"
            or provenance["api_seeded"] is not False
            or provenance["independently_discovered"] is not True
        ):
            raise ValidationError(
                "독립적으로 발견한 브랜드 소유 공식 자료만 이 경로에 넣을 수 있습니다."
            )
        source_url(provenance["discovery_url"])
        if provenance["access"] != "MANUAL_PUBLIC":
            raise ValidationError("접근 거부·수집 제한 자료를 다른 경로로 우회할 수 없습니다.")
        if payload["campaign"].get("kind") not in KINDS:
            raise ValueError
        if payload.get("publication_mode", "WITH_LOGO") not in {"WITH_LOGO", "TEXT_ONLY"}:
            raise ValueError
        profile = payload["campaign"]["kind"] == "BUSINESS_PROFILE"
        if profile:
            if (
                payload["campaign"].get("intent") != "FACTUAL_PROFILE"
                or "published_on" not in payload["campaign"]
                or "active_until" not in payload["campaign"]
                or payload["campaign"]["published_on"] is not None
                or payload["campaign"]["active_until"] is not None
            ):
                raise ValueError
            logo = payload.get("logo", {})
            if not text_only(payload) and (
                logo.get("use_context") not in {None, "FACTUAL_DIRECTORY_IDENTIFICATION"}
                or logo.get("use_review")
                not in {None, "PERMISSION_EVIDENCE", "CONTEXTUAL_ASSESSMENT"}
            ):
                raise ValueError
        elif payload["campaign"].get("intent", "HISTORICAL") not in {
            "HISTORICAL",
            "OFFICIAL_ANNOUNCEMENT",
            "CURRENT_RECRUITMENT",
        }:
            raise ValueError
        if text_only(payload) and (
            payload.get("logo", {}).get("rights_status") not in {None, "UNKNOWN", "RESTRICTED"}
            or payload.get("logo", {}).get("rights_basis")
        ):
            raise ValidationError("로고 없는 공개에는 로고 권리 승인 주장을 넣지 마세요.")
        if text_only(payload) and any(
            payload.get("logo", {}).get(key) for key in ("use_context", "use_review")
        ):
            raise ValidationError("미사용 로고의 사용 검토를 승인한 것으로 기록하지 마세요.")
        if not isinstance(payload["fields"], dict) or set(payload["fields"]) - set(FIELDS):
            raise ValueError
        allowed = [
            (
                provenance,
                {
                    "origin",
                    "api_seeded",
                    "independently_discovered",
                    "discovery_url",
                    "checked_on",
                    "access",
                    "ownership_basis",
                    "storage_basis",
                },
            ),
            (
                payload["campaign"],
                {
                    "kind",
                    "intent",
                    "source_url",
                    "checked_on",
                    "published_on",
                    "summary",
                    "relationship_basis",
                    "active_until",
                },
            ),
            (
                payload.get("logo", {}),
                {
                    "source_url",
                    "source_page_url",
                    "checked_on",
                    "rights_status",
                    "usage_conditions",
                    "rights_basis",
                    "quality_review",
                    "source_basis",
                    "use_context",
                    "use_review",
                },
            ),
            *(
                (item, {"value", "source_url", "checked_on", "basis"})
                for item in payload["fields"].values()
            ),
        ]
        for section, keys in allowed:
            if not isinstance(section, dict) or set(section) - keys:
                raise ValueError
            if any(
                value is not None and not isinstance(value, (str, bool))
                for value in section.values()
            ):
                raise ValueError
            if any(
                isinstance(value, bool) and key not in {"api_seeded", "independently_discovered"}
                for key, value in section.items()
            ):
                raise ValueError
            if not isinstance(section, dict):
                raise ValueError
            for key, value in section.items():
                if key.endswith("url") and value:
                    source_url(value)
                if key.endswith("_on") or key == "active_until":
                    if value and (
                        not isinstance(value, str)
                        or date.fromisoformat(value) > timezone.localdate()
                        and key != "active_until"
                    ):
                        raise ValueError
        effort = payload.get("effort", {})
        if not isinstance(effort, dict) or set(effort) - {
            "discovery_seconds",
            "verification_seconds",
            "measurement_note",
        }:
            raise ValueError
        for key in ("discovery_seconds", "verification_seconds"):
            value = effort.get(key)
            if value is not None and (type(value) not in {int, float} or not 0 <= value <= 86400):
                raise ValueError
        if effort.get("measurement_note") is not None and not isinstance(
            effort["measurement_note"], str
        ):
            raise ValueError
        notes = payload.get("notes", [])
        if not isinstance(notes, list) or any(
            not isinstance(note, str) or len(note) > 2000 for note in notes
        ):
            raise ValueError
        if len(json.dumps(payload, ensure_ascii=False).encode()) > 50000:
            raise ValueError
        for field in FIELDS:
            item = payload["fields"].get(field, {})
            if item.get("value") is not None and (
                not isinstance(item["value"], str)
                or len(item["value"])
                > {"legal_name": 120, "website": 1000, "description": 300, "products": 5000}[field]
            ):
                raise ValueError
        if payload["fields"].get("website", {}).get("value"):
            source_url(payload["fields"]["website"]["value"])
        # Never accept hidden extra API payloads, even when the origin flag is renamed.
        if set(payload) - {
            "version",
            "candidate_id",
            "brand",
            "provenance",
            "fields",
            "campaign",
            "logo",
            "effort",
            "notes",
            "publication_mode",
        }:
            raise ValueError
    except (KeyError, ValueError, TypeError, AttributeError):
        raise ValidationError("공식 자료 묶음의 항목·출처·날짜 형식을 확인해 주세요.") from None


def hold_reasons(payload, *, logo=None, today=None):
    """Return only missing/stale fields to research again, never invented defaults."""
    validate_payload(payload)
    today = today or timezone.localdate()
    holds = []

    def require(section, prefix, keys):
        for key in keys:
            value = section.get(key)
            if not isinstance(value, str) or not value.strip():
                holds.append(f"{prefix}.{key}")
        checked = section.get("checked_on")
        if checked and date.fromisoformat(checked) < today - timedelta(days=30):
            holds.append(f"{prefix}.stale_check")

    require(payload["provenance"], "provenance", ["checked_on", "ownership_basis", "storage_basis"])
    for field in FIELDS:
        require(
            payload["fields"].get(field, {}), field, ["value", "source_url", "checked_on", "basis"]
        )
    campaign = payload["campaign"]
    require(
        campaign,
        "campaign",
        ["source_url", "checked_on", "summary", "relationship_basis"]
        + ([] if campaign["kind"] == "BUSINESS_PROFILE" else ["published_on"]),
    )
    if campaign.get("intent") == "CURRENT_RECRUITMENT":
        if (
            campaign["kind"] != "CREATOR_RECRUITMENT"
            or not campaign.get("active_until")
            or date.fromisoformat(campaign["active_until"]) < today
        ):
            holds.append("campaign.current_recruitment_unverified")
    if text_only(payload):
        if logo is not None:
            holds.append("logo.text_only_has_image")
        return holds
    logo_source = payload.get("logo", {})
    require(
        logo_source,
        "logo",
        [
            "source_url",
            "source_page_url",
            "checked_on",
            "usage_conditions",
            "rights_basis",
            "quality_review",
        ],
    )
    if campaign["kind"] == "BUSINESS_PROFILE":
        # Asset provenance and a reviewed identification context are separate from
        # finding a URL or proving permission. Both remain in the pinned snapshot.
        require(logo_source, "logo", ["source_basis", "use_context", "use_review"])
        if len(logo_review_basis(payload, uuid.UUID(int=0))) > 2000:
            holds.append("logo.review_basis_too_long")
    if logo_source.get("rights_status") != "REVIEWED":
        holds.append("logo.rights_unreviewed")
    if not logo:
        holds.append("logo.file_and_pixels_unverified")
    return holds


def duplicate_holds(payload, candidate_id):
    brand, operator = identity(payload)
    holds = []
    for existing in OfficialSourceCandidate.objects.exclude(pk=candidate_id):
        other_brand, other_operator = identity(existing.payload)
        if brand == other_brand and (
            not operator or not other_operator or operator == other_operator
        ):
            holds.append("identity.existing_brand_candidate")
    # Domain changes require review, while distinct brands under one operator stay distinct.
    own = (
        OfficialSourceCandidate.objects.filter(pk=candidate_id)
        .values_list("company_id", flat=True)
        .first()
    )
    for entry in CompanyDirectoryEntry.objects.exclude(pk=own).only("name", "website"):
        if " ".join(unicodedata.normalize("NFKC", entry.name).casefold().split()) == brand:
            holds.append("identity.existing_directory_brand")
    return sorted(set(holds))


def require_manager(actor):
    require_directory_manager(actor)
    if not actor.has_perm("advertiser_research.change_officialsourcecandidate"):
        raise PermissionDenied


def lock_pipeline():
    # Transaction-scoped across every operator/process, without a policy flag or external lock.
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [726260001])


def lock_candidate(candidate_id):
    lock_pipeline()
    company_id = (
        OfficialSourceCandidate.objects.filter(pk=candidate_id)
        .values_list("company_id", flat=True)
        .first()
    )
    if company_id:
        CompanyDirectoryEntry.objects.select_for_update().get(pk=company_id)
    candidate = OfficialSourceCandidate.objects.select_for_update().get(pk=candidate_id)
    if candidate.deleted_company_id:
        raise ValidationError("삭제 기록에 보존된 후보는 변경하거나 다시 등록할 수 없습니다.")
    return candidate


def demote(entry, reason, actor=None):
    if CompanyDirectoryEntry.objects.filter(pk=entry.pk, status="PUBLISHED").update(
        status="DRAFT", updated_at=timezone.now()
    ):
        entry.status = "DRAFT"
        OperationLog.objects.create(
            actor=actor, directory_entry=entry, action="공식 자료 재검수 대기", reason=reason[:1000]
        )


def record(candidate, actor, action, reason, holds):
    review = OfficialSourceReview.objects.create(
        candidate=candidate,
        revision=candidate.revision,
        action=action,
        payload=copy.deepcopy(candidate.payload),
        digest=candidate.digest,
        logo=candidate.logo,
        holds=holds,
        reason=reason,
        actor=actor,
    )
    OperationLog.objects.create(
        actor=actor,
        directory_entry=candidate.company,
        action="공식 자료 후보 검수",
        reason=f"{candidate.pk} · {action} · v{candidate.revision} · {reason}"[:1000],
    )
    return review


@advertiser_write()
def save_candidate(actor, payload, *, expected_revision, upload=None, reason="공식 자료 수동 접수"):
    require_manager(actor)
    validate_payload(payload)
    if not reason.strip() or len(reason) > 2000:
        raise ValidationError("접수 사유를 2000자 이내로 입력해 주세요.")
    lock_pipeline()
    current = OfficialSourceCandidate.objects.filter(pk=payload["candidate_id"]).first()
    if current and current.company_id:
        CompanyDirectoryEntry.objects.select_for_update().get(pk=current.company_id)
    if current and current.company_id and api_derived_entry(current.company):
        require_advertiser_derivation()
    if current is None and not actor.has_perm("advertiser_research.add_officialsourcecandidate"):
        raise PermissionDenied
    candidate, created = OfficialSourceCandidate.objects.select_for_update().get_or_create(
        pk=payload["candidate_id"],
        defaults={"brand": payload["brand"], "payload": payload},
    )
    if candidate.deleted_company_id:
        raise ValidationError("삭제 기록에 보존된 후보는 다시 접수할 수 없습니다.")
    if candidate.revision != expected_revision:
        raise ValidationError("다른 검수 내용이 저장되었습니다. 후보를 새로 열어 주세요.")
    logo = normalize_logo(upload) if upload else candidate.logo
    if text_only(payload) and (upload is not None or logo is not None):
        raise ValidationError(
            "로고 없는 공개에는 이미지 업로드나 보존된 로고를 사용할 수 없습니다."
        )
    digest = fingerprint(payload, logo)
    if not created and digest == candidate.digest:
        return candidate, False
    if candidate.company_id:
        if identity(payload) != identity(candidate.payload):
            raise ValidationError(
                "인계한 기업의 브랜드·운영 법인을 다른 기업으로 바꿀 수 없습니다."
            )
        demote(candidate.company, "공식 자료 갱신 · 기존 승인 무효화", actor)
    candidate.brand, candidate.payload, candidate.logo, candidate.digest = (
        payload["brand"],
        copy.deepcopy(payload),
        logo,
        digest,
    )
    brand, operator = identity(payload)
    candidate.identity_key = (
        hashlib.sha256(f"{brand}\n{operator}".encode()).hexdigest() if operator else None
    )
    candidate.revision += 1
    candidate.approved_review, candidate.status = None, "HELD"
    candidate.full_clean()
    candidate.save()
    holds = hold_reasons(payload, logo=logo) + duplicate_holds(payload, candidate.pk)
    record(candidate, actor, "INTAKE", reason, holds)
    return candidate, True


@advertiser_write()
def review_candidate(
    actor, candidate_id, *, expected_revision, approve, reason, for_registration=False
):
    require_manager(actor)
    if not reason.strip() or len(reason) > 2000:
        raise ValidationError("검수 사유를 2000자 이내로 입력해 주세요.")
    candidate = lock_candidate(candidate_id)
    if candidate.company_id and api_derived_entry(candidate.company):
        require_advertiser_derivation()
    if candidate.revision != expected_revision:
        raise ValidationError("후보 상태가 바뀌었습니다. 새로 열어 주세요.")
    holds = (
        hold_reasons(candidate.payload, logo=candidate.logo)
        + duplicate_holds(candidate.payload, candidate.pk)
        + (registration_holds(candidate) if for_registration else [])
    )
    if approve and holds:
        raise ValidationError("보류 항목을 먼저 확인해 주세요: " + ", ".join(holds))
    if candidate.company_id:
        demote(candidate.company, "공식 자료 재검수 · 명시적 재공개 필요", actor)
    candidate.revision += 1
    review = record(candidate, actor, "APPROVE" if approve else "HOLD", reason, holds)
    candidate.status = "READY" if approve else "HELD"
    candidate.approved_review = review if approve else None
    candidate.save(update_fields=["revision", "status", "approved_review", "updated_at"])
    return candidate


@advertiser_write()
def register_draft(actor, candidate_id, *, expected_revision):
    require_manager(actor)
    candidate = lock_candidate(candidate_id)
    permissions = ["matching.add_companydirectoryentry", "matching.add_companyadvertisingevidence"]
    if not text_only(candidate.payload):
        permissions.append("matching.add_companylogocandidate")
    if not all(actor.has_perm(permission) for permission in permissions):
        raise PermissionDenied
    if candidate.company_id and api_derived_entry(candidate.company):
        require_advertiser_derivation()
    if candidate.revision != expected_revision:
        raise ValidationError("후보가 변경되었습니다. 다시 검수해 주세요.")
    if candidate.company_id and candidate.status == "REGISTERED":
        return candidate.company, False
    review = candidate.approved_review
    holds = hold_reasons(candidate.payload, logo=candidate.logo) + duplicate_holds(
        candidate.payload, candidate.pk
    )
    if (
        candidate.status != "READY"
        or holds
        or not review
        or review.digest != fingerprint(candidate.payload, candidate.logo)
    ):
        raise ValidationError(
            "현재 내용으로 승인되고 보류 항목이 없는 후보만 초안 인계할 수 있습니다."
        )
    if text_only(candidate.payload) and candidate.company_id and hasattr(candidate.company, "logo"):
        raise ValidationError("로고 없는 공개 대상에 적용된 이미지가 있습니다.")
    fields = {key: candidate.payload["fields"][key]["value"] for key in FIELDS}
    created = candidate.company_id is None
    entry = candidate.company if candidate.company_id else CompanyDirectoryEntry(created_by=actor)
    entry.name, entry.website = candidate.brand, fields["website"]
    entry.description, entry.products = fields["description"], fields["products"]
    entry.status, entry.updated_by = "DRAFT", actor
    entry.full_clean()
    entry.save()
    campaign = candidate.payload["campaign"]
    evidence = CompanyAdvertisingEvidence(
        entry=entry,
        source="OTHER",
        url=campaign["source_url"],
        title=campaign["summary"][:300],
        checked_on=date.fromisoformat(campaign["checked_on"]),
        published_on=date.fromisoformat(campaign["published_on"])
        if campaign.get("published_on")
        else None,
        internal_note=f"공식 자료 검수 {review.pk} · {KINDS[campaign['kind']]}",
    )
    evidence.full_clean()
    evidence.save()
    if not text_only(candidate.payload):
        logo = candidate.payload["logo"]
        CompanyLogoCandidate.objects.create(
            entry=entry,
            content=candidate.logo,
            source_url=logo["source_url"],
            source_page_url=logo["source_page_url"],
            usage_conditions=logo["usage_conditions"],
            rights_status="REVIEWED",
            rights_basis=logo_review_basis(candidate.payload, review.pk),
            created_by=actor,
        )
    candidate.company, candidate.status = entry, "REGISTERED"
    candidate.save(update_fields=["company", "status", "updated_at"])
    record(
        candidate,
        actor,
        "REGISTER",
        "비공개 초안 인계 · 로고 생략 · 공개 별도 검수"
        if text_only(candidate.payload)
        else "비공개 초안 인계 · 로고 적용 및 공개 별도 검수",
        [],
    )
    return entry, created


def registration_holds(candidate):
    # Old exact published text rows keep their migration exception; new intake does not.
    if text_only(candidate.payload) and (
        not candidate.company_id or candidate.company.logo_required
    ):
        return ["registration.logo_required"]
    return []


def validate_official_publication(entry):
    """Additive to all existing publication gates, including mixed-source purpose checks."""
    candidate = (
        OfficialSourceCandidate.objects.filter(company=entry)
        .select_related("approved_review")
        .first()
    )
    if not candidate:
        return
    if api_derived_entry(entry):
        require_advertiser_derivation()
    review = candidate.approved_review
    if (
        not review
        or review.digest != fingerprint(candidate.payload, candidate.logo)
        or review.digest != fingerprint(review.payload, review.logo)
        or hold_reasons(review.payload, logo=review.logo)
    ):
        raise ValidationError("공식 자료 검수 기록을 다시 확인해 주세요.")
    fields = review.payload["fields"]
    if (
        entry.name != review.payload["brand"]
        or normalized_url(entry.website) != normalized_url(fields["website"]["value"])
        or entry.description != fields["description"]["value"]
        or entry.products != fields["products"]["value"]
    ):
        raise ValidationError("기업 내용이 공식 자료 승인 기록과 다릅니다.")
    campaign = review.payload["campaign"]
    if not entry.evidence.filter(
        source="OTHER",
        candidate=None,
        url=campaign["source_url"],
        title=campaign["summary"][:300],
        checked_on=campaign["checked_on"],
        published_on=campaign.get("published_on"),
    ).exists():
        raise ValidationError("승인된 공식 캠페인 근거를 보존해 주세요.")
    from matching.models import CompanyDirectoryLogo, CompanyLogoReview

    current = CompanyDirectoryLogo.objects.filter(entry=entry).first()
    if text_only(review.payload):
        if candidate.logo is not None or review.logo is not None or current is not None:
            raise ValidationError("로고 없는 공개에는 이미지가 포함될 수 없습니다.")
        return
    logo = review.payload["logo"]
    approved_logos = CompanyLogoReview.objects.filter(
        candidate__entry=entry,
        candidate__status="APPLIED",
        candidate__applied_version=current.version if current else None,
        source_url=logo["source_url"],
        source_page_url=logo["source_page_url"],
        rights_status="REVIEWED",
        rights_basis=logo_review_basis(review.payload, review.pk),
        usage_conditions=logo["usage_conditions"],
        pk=F("candidate__approved_review"),
    )
    if (
        not current
        or bytes(current.content) != bytes(review.logo or b"")
        or not any(bytes(item.content) == bytes(current.content) for item in approved_logos)
    ):
        raise ValidationError("공식 출처 로고를 기존 권리 검수·적용 절차에서 확인해 주세요.")


def campaign_label(payload, *, today=None):
    campaign = payload["campaign"]
    if campaign["kind"] == "BUSINESS_PROFILE":
        return "공식 기업 정보 · 협업 의사 미확인"
    today = today or timezone.localdate()
    active = (
        campaign.get("intent") == "CURRENT_RECRUITMENT"
        and campaign["kind"] == "CREATOR_RECRUITMENT"
        and campaign.get("active_until")
        and date.fromisoformat(campaign["active_until"]) >= today
        and campaign.get("checked_on")
        and date.fromisoformat(campaign["checked_on"]) >= today - timedelta(days=30)
    )
    suffix = (
        " · 모집 기간 확인"
        if active
        else " · 협업 모집 미확인"
        if campaign.get("intent") == "OFFICIAL_ANNOUNCEMENT"
        else " · 과거 사례"
    )
    return KINDS[campaign["kind"]] + suffix
