"""사람이 완성한 묶음만 비공개 초안으로 저장. 외부 호출·자동 판정·공개는 하지 않는다."""

import base64
import hashlib
import io
import json
import uuid
from datetime import date as calendar_date
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils import timezone

from matching.directory_services import require_directory_manager
from matching.directory_validation import company_dedup_key
from matching.logos import normalize_logo
from matching.models import (
    AdvertisingCandidate,
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
    CompanyLogoCandidate,
    OperationLog,
)

from .bundles import research_url
from .models import (
    BrandSuggestion,
    EvidenceContext,
    ReviewedBatchItem,
    ReviewedBatchReceipt,
    VideoSnapshot,
)

MAX_ROWS = 20
MAX_UPLOAD = 10 * 1024 * 1024
REVIEW_FLAGS = (
    "paid_relationship_reviewed",
    "brand_operator_reviewed",
    "copy_reviewed",
    "visual_reviewed",
    "logo_identity_reviewed",
    "logo_ratio_background_reviewed",
    "logo_small_size_reviewed",
    "logo_usage_reviewed",
    "duplicates_reviewed",
)


def require_batch_manager(actor):
    require_directory_manager(actor)
    for permission in (
        "matching.add_companydirectoryentry",
        "matching.add_companyadvertisingevidence",
        "matching.add_companylogocandidate",
    ):
        if not actor.has_perm(permission):
            raise PermissionDenied


def text(row, key, maximum):
    value = row.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValidationError(f"{key}: 확인한 값을 입력해 주세요 (최대 {maximum}자).")
    return value.strip()


def date(row, key, max_days):
    value = calendar_date.fromisoformat(text(row, key, 10))
    age = (timezone.localdate() - value).days
    if not 0 <= age <= max_days:
        raise ValidationError(f"{key}: 최근 {max_days}일 내 확인일이 필요합니다.")
    return value.isoformat()


def host(url):
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def parse_uuid(value):
    if not isinstance(value, str):
        raise ValueError("UUID 값은 문자열이어야 합니다.")
    return uuid.UUID(value)


def require_confirmation_deadline(prepared):
    try:
        deadline = datetime.fromisoformat(prepared["confirmation_expires_at"])
        if timezone.is_naive(deadline) or deadline <= timezone.now():
            raise ValueError
    except (KeyError, ValueError, TypeError):
        raise ValidationError(
            "미리보기 확인 시간이 만료되었습니다. 현재 원문으로 다시 검토해 주세요."
        ) from None


def read_manifest(content):
    if len(content) > MAX_UPLOAD:
        raise ValidationError("10MB 이하의 검토 JSON을 선택해 주세요.")
    try:
        data = json.loads(content)
        batch_id = str(parse_uuid(data["batch_id"]))
        rows = data["companies"]
        if (
            type(data.get("version")) is not int
            or data["version"] != 1
            or not isinstance(rows, list)
            or not 1 <= len(rows) <= MAX_ROWS
        ):
            raise ValueError
        if any(not isinstance(row, dict) for row in rows):
            raise ValueError
    except (ValueError, KeyError, TypeError, UnicodeError):
        raise ValidationError("버전 1의 검토 묶음 (기업 1–20개)을 확인해 주세요.") from None
    # The original digest also binds held rows. No raw manifest is written to a model.
    digest = hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    return {"batch_id": batch_id, "digest": digest, "companies": rows}


def prepare_row(row):
    sid = uuid.UUID(text(row, "suggestion_id", 36))
    suggestion = BrandSuggestion.objects.select_related("candidate").get(pk=sid)
    if (
        type(row.get("expected_revision")) is not int
        or row["expected_revision"] != suggestion.revision
    ):
        raise ValidationError("검수 버전이 변경되었습니다. 새로 검토해 주세요.")
    if (
        suggestion.candidate.url
        != "https://www.youtube.com/watch?v=" + suggestion.candidate.video_id
    ):
        raise ValidationError("영상 ID와 현재 YouTube 원문 URL을 확인해 주세요.")
    snapshot = VideoSnapshot.objects.get(candidate=suggestion.candidate)
    now = timezone.now()
    if not snapshot.available or not snapshot.payload or snapshot.expires_at <= now:
        raise ValidationError("원문이 없거나 만료되었습니다. 기존 원문 갱신 절차를 이용해 주세요.")
    if (
        suggestion.status == "IGNORED"
        or suggestion.candidate.status == "IGNORED"
        or suggestion.recheck_required
    ):
        raise ValidationError("제외·재검수 후보는 개별 검수를 먼저 완료해 주세요.")
    if any(row.get(flag) is not True for flag in REVIEW_FLAGS):
        raise ValidationError(
            "유료 관계·화면·기업·소개·로고·중복의 사람 검토를 모두 기록해 주세요."
        )
    fields = {
        key: text(row, key, limit)
        for key, limit in (
            ("brand", 120),
            ("operator", 120),
            ("description", 300),
            ("products", 300),
            ("company_source_excerpt", 1000),
            ("paid_quote", 1000),
            ("visual_note", 1000),
            ("logo_usage_conditions", 2000),
            ("logo_rights_basis", 2000),
        )
    }
    if fields["brand"].casefold() != suggestion.brand.strip().casefold():
        raise ValidationError("선택 후보의 브랜드와 다릅니다. 후보를 먼저 개별 검토해 주세요.")
    for key in ("website", "company_source", "logo_source_url", "logo_source_page"):
        fields[key] = research_url(text(row, key, 1000))
    if host(fields["logo_source_page"]) not in {
        host(fields["website"]),
        host(fields["company_source"]),
    }:
        raise ValidationError("로고는 해당 브랜드·기업 공식 페이지에서 확인해 주세요.")
    fields["checked_on"] = date(row, "checked_on", 7)
    fields["logo_checked_on"] = date(row, "logo_checked_on", 30)
    location = row.get("paid_source_field")
    if location not in {"title", "description"} or fields["paid_quote"] not in snapshot.payload.get(
        location, ""
    ):
        raise ValidationError("사람이 확인한 유료 고지 인용과 현재 원문 위치를 확인해 주세요.")
    for key in (
        "company_source_excerpt",
        "description",
        "products",
        "visual_note",
        "logo_usage_conditions",
        "logo_rights_basis",
    ):
        if len(fields["paid_quote"]) >= 8 and fields["paid_quote"] in fields[key]:
            raise ValidationError(
                "YouTube 유료 고지 인용은 별도 원문 위치에만 기록해 주세요. 기업·로고 자료에 복사하지 않습니다."
            )
    timestamp = row.get("visual_timestamp_seconds")
    if type(timestamp) is not int or not 0 <= timestamp <= 7 * 24 * 3600:
        raise ValidationError("관련 브랜드 화면을 실제 확인한 재생 시각(초)을 입력해 주세요.")
    try:
        raw = base64.b64decode(text(row, "logo_base64", 3 * 1024 * 1024), validate=True)
    except (ValueError, TypeError):
        raise ValidationError("로고 파일의 base64 값을 확인해 주세요.") from None
    content = normalize_logo(SimpleUploadedFile("reviewed-logo", raw))
    from PIL import Image

    with Image.open(io.BytesIO(content)) as image:
        if min(image.size) < 16 or max(image.size) < 64 or not image.getbbox():
            raise ValidationError("빈 이미지·너무 작은 로고는 보류하고 공식 원본을 확인해 주세요.")
    key = company_dedup_key(fields["brand"], fields["website"])
    existing = CompanyDirectoryEntry.objects.filter(dedup_key=key).first()
    requested = row.get("entry_id")
    if requested is not None:
        existing = CompanyDirectoryEntry.objects.get(pk=parse_uuid(requested))
        if existing.dedup_key != key:
            raise ValidationError("선택 기업의 브랜드·공식 사이트가 묶음과 다릅니다.")
    if existing:
        if existing.status != "DRAFT" or existing.linked_business_id:
            raise ValidationError("기존 공개·연결 기업은 일괄 초안 저장에서 변경하지 않습니다.")
        if not requested or row.get("expected_updated_at") != existing.updated_at.isoformat():
            raise ValidationError("기존 초안의 ID와 수정 시각을 확인해 다시 선택해 주세요.")
    if suggestion.company_id and suggestion.company_id != getattr(existing, "pk", None):
        raise ValidationError(
            "이미 다른 기업으로 확정된 후보입니다. 기업 연결을 개별 검토해 주세요."
        )
    # Ambiguous names/domains remain operator decisions, never automatic company merges.
    matches = list(
        CompanyDirectoryEntry.objects.filter(website__icontains=host(fields["website"]))
        .exclude(pk=getattr(existing, "pk", None))
        .values_list("name", flat=True)[:8]
    )
    return {
        **fields,
        "suggestion_id": str(sid),
        "expected_revision": suggestion.revision,
        "candidate_id": str(suggestion.candidate_id),
        "video_url": suggestion.candidate.url,
        "video_id": suggestion.candidate.video_id,
        "snapshot_fetched_at": snapshot.fetched_at.isoformat(),
        "expires_at": snapshot.expires_at.isoformat(),
        "snapshot_digest": hashlib.sha256(
            json.dumps(snapshot.payload, sort_keys=True).encode()
        ).hexdigest(),
        "entry_id": str(existing.pk) if existing else None,
        "expected_updated_at": existing.updated_at.isoformat() if existing else None,
        "dedup_key": key,
        "logo_content": content,
        "logo_preview_base64": base64.b64encode(content).decode(),
        "logo_sha256": hashlib.sha256(content).hexdigest(),
        "paid_source_field": location,
        "visual_timestamp_seconds": timestamp,
        "review_flags": {flag: True for flag in REVIEW_FLAGS},
        "operator_payer_note": "공식 운영 주체 확인; 광고비 지급 계약 법인 증명 아님",
        "related_domains": matches,
        "pending_duplicates": list(
            BrandSuggestion.objects.filter(brand__iexact=fields["brand"])
            .exclude(pk=sid)
            .exclude(status="IGNORED")
            .values_list("id", flat=True)[:8]
        ),
    }


def preview_manifest(actor, manifest):
    require_batch_manager(actor)
    prepared, held, seen_keys, seen_suggestions = [], [], set(), set()
    for index, row in enumerate(manifest["companies"]):
        try:
            value = prepare_row(row)
            if value["dedup_key"] in seen_keys or value["suggestion_id"] in seen_suggestions:
                raise ValidationError("같은 기업·영상은 묶음에서 한 번만 선택해 주세요.")
            seen_keys.add(value["dedup_key"])
            seen_suggestions.add(value["suggestion_id"])
            prepared.append(value)
        except (
            ValidationError,
            ValueError,
            TypeError,
            BrandSuggestion.DoesNotExist,
            VideoSnapshot.DoesNotExist,
            CompanyDirectoryEntry.DoesNotExist,
        ) as exc:
            held.append(
                {
                    "row": index + 1,
                    "reason": " ".join(exc.messages)
                    if isinstance(exc, ValidationError)
                    else "후보·기업·날짜·파일 형식을 확인해 주세요.",
                }
            )
    return {
        "batch_id": manifest["batch_id"],
        "digest": manifest["digest"],
        "companies": prepared,
        "held": held,
        "actor_id": actor.pk,
        "confirmation_expires_at": min(
            [timezone.now() + timedelta(minutes=15)]
            + [datetime.fromisoformat(row["expires_at"]) for row in prepared]
        ).isoformat(),
    }


@transaction.atomic
def save_batch(actor, prepared):
    require_batch_manager(actor)
    if prepared["actor_id"] != actor.pk or not 1 <= len(prepared["companies"]) <= MAX_ROWS:
        raise ValidationError("검토한 운영자와 저장 대상을 확인해 주세요.")
    require_confirmation_deadline(prepared)
    receipt, _ = ReviewedBatchReceipt.objects.get_or_create(
        pk=prepared["batch_id"], defaults={"actor": actor, "digest": prepared["digest"]}
    )
    receipt = ReviewedBatchReceipt.objects.select_for_update().get(pk=receipt.pk)
    require_confirmation_deadline(prepared)
    if receipt.actor_id != actor.pk or receipt.digest != prepared["digest"]:
        raise ValidationError("이미 사용한 묶음 ID입니다. 다른 내용은 새 묶음으로 검토해 주세요.")
    if receipt.results:
        return receipt.results
    # Same lock order as import/expiry/review: candidate, suggestion, then snapshot/entry.
    ids = sorted({row["candidate_id"] for row in prepared["companies"]})
    list(AdvertisingCandidate.objects.filter(pk__in=ids).select_for_update().order_by("video_id"))
    require_confirmation_deadline(prepared)
    list(
        BrandSuggestion.objects.filter(
            pk__in=[row["suggestion_id"] for row in prepared["companies"]]
        )
        .select_for_update()
        .order_by("pk")
    )
    list(
        CompanyDirectoryEntry.objects.filter(
            pk__in=[row["entry_id"] for row in prepared["companies"] if row["entry_id"]]
        )
        .select_for_update()
        .order_by("pk")
    )
    require_confirmation_deadline(prepared)
    results = []
    for row in prepared["companies"]:
        require_confirmation_deadline(prepared)
        suggestion = BrandSuggestion.objects.get(pk=row["suggestion_id"])
        snapshot = VideoSnapshot.objects.get(candidate_id=row["candidate_id"])
        digest = hashlib.sha256(json.dumps(snapshot.payload, sort_keys=True).encode()).hexdigest()
        if (
            suggestion.revision != row["expected_revision"]
            or suggestion.recheck_required
            or suggestion.status == "IGNORED"
            or suggestion.candidate.status == "IGNORED"
            or not snapshot.available
            or snapshot.expires_at <= timezone.now()
            or snapshot.fetched_at.isoformat() != row["snapshot_fetched_at"]
            or snapshot.expires_at.isoformat() != row["expires_at"]
            or suggestion.candidate_id != uuid.UUID(row["candidate_id"])
            or suggestion.candidate.url != row["video_url"]
            or suggestion.brand.strip().casefold() != row["brand"].casefold()
            or digest != row["snapshot_digest"]
        ):
            raise ValidationError(
                "미리보기 후 원문·검수 결과가 변경되었습니다. 다시 검토해 주세요."
            )
        if row["entry_id"]:
            entry = CompanyDirectoryEntry.objects.select_for_update().get(pk=row["entry_id"])
            if (
                entry.updated_at.isoformat() != row["expected_updated_at"]
                or entry.status != "DRAFT"
                or entry.linked_business_id
            ):
                raise ValidationError("미리보기 후 기업이 변경되었습니다. 다시 검토해 주세요.")
        else:
            entry = CompanyDirectoryEntry(
                name=row["brand"], website=row["website"], created_by=actor
            )
        require_confirmation_deadline(prepared)
        entry.description, entry.products, entry.updated_by = (
            row["description"],
            row["products"],
            actor,
        )
        identity = {
            key: row[key]
            for key in (
                "brand",
                "operator",
                "video_url",
                "video_id",
                "company_source",
                "company_source_excerpt",
                "checked_on",
                "operator_payer_note",
                "visual_note",
                "visual_timestamp_seconds",
                "review_flags",
                "logo_checked_on",
                "logo_sha256",
                "logo_source_url",
                "logo_source_page",
                "logo_usage_conditions",
                "logo_rights_basis",
            )
        }
        identity["paid_quote_sha256"] = hashlib.sha256(row["paid_quote"].encode()).hexdigest()
        identity["paid_source_field"] = row["paid_source_field"]
        identity["source_candidate_id"] = row["candidate_id"]
        identity["reviewed_by_id"] = str(actor.pk)
        memo = "운영자 검토 묶음: " + json.dumps(identity, ensure_ascii=False)
        entry.internal_note = (entry.internal_note + "\n" + memo).strip()
        entry.full_clean()
        entry.save()
        evidence = (
            entry.evidence.filter(candidate=suggestion.candidate).first()
            or entry.evidence.filter(url=row["video_url"]).first()
        )
        if not evidence:
            evidence = CompanyAdvertisingEvidence(
                entry=entry, candidate=suggestion.candidate, source="YOUTUBE", url=row["video_url"]
            )
        evidence.candidate = suggestion.candidate
        evidence.checked_on = calendar_date.fromisoformat(row["checked_on"])
        # API metadata is not copied into durable memo/receipt. Expiry uses the candidate relationship.
        evidence.title, evidence.channel_name, evidence.published_on = (
            suggestion.candidate.title,
            suggestion.candidate.channel_name,
            suggestion.candidate.published_on,
        )
        evidence.internal_note = (
            "현재 제목·설명과 관련 화면을 사람이 확인함. 전체 음성·영상 검토 아님. "
            + row["operator_payer_note"]
        )
        evidence.full_clean()
        evidence.save()
        EvidenceContext.objects.update_or_create(
            candidate=suggestion.candidate,
            company=entry,
            defaults={
                "evidence": evidence,
                "kind": "PAID",
                "product": row["products"],
                "excerpt": "사람의 현재 유료 관계 확인 기록; 원문 인용은 만료 대상 후보에서 확인",
                "timestamp_seconds": row["visual_timestamp_seconds"],
                "reviewed_by": actor,
                "reviewed_at": timezone.now(),
                "api_metadata_expires_at": snapshot.expires_at,
            },
        )
        logo = CompanyLogoCandidate(
            entry=entry,
            content=row["logo_content"],
            source_url=row["logo_source_url"],
            source_page_url=row["logo_source_page"],
            usage_conditions=row["logo_usage_conditions"],
            rights_status="REVIEWED",
            rights_basis=row["logo_rights_basis"],
            created_by=actor,
        )
        logo.full_clean()
        logo.save()  # PENDING: existing separate approval/application remains mandatory.
        ReviewedBatchItem.objects.create(
            receipt=receipt,
            entry=entry,
            suggestion=suggestion,
            logo_candidate_id=logo.pk,
            checks={
                **identity,
                "expected_revision": row["expected_revision"],
                "snapshot_digest": row["snapshot_digest"],
                "expires_at": row["expires_at"],
                "copy_digest": copy_digest(entry),
            },
        )
        OperationLog.objects.create(
            actor=actor,
            directory_entry=entry,
            action="검토 묶음 초안 저장",
            reason=f"묶음 {receipt.pk} · 영상 후보 {suggestion.candidate_id} · 로고 {row['logo_sha256']}",
        )
        results.append(
            {
                "entry_id": str(entry.pk),
                "suggestion_id": str(suggestion.pk),
                "logo_candidate_id": str(logo.pk),
                "status": "DRAFT",
            }
        )
    require_confirmation_deadline(prepared)
    receipt.results = results
    receipt.save(update_fields=["results"])
    require_confirmation_deadline(prepared)
    return results


def copy_digest(entry):
    return hashlib.sha256(
        json.dumps(
            [entry.name, entry.website, entry.description, entry.products], ensure_ascii=False
        ).encode()
    ).hexdigest()


def validate_batch_publication(entry):
    """새 묶음으로 저장한 기업만 별도 품질 관문을 적용한다. 기존 항목에는 소급하지 않는다."""
    record = entry.batch_reviews.select_related("suggestion").order_by("-created_at", "-pk").first()
    if record is None:
        return
    suggestion, checks = record.suggestion, record.checks
    snapshot = VideoSnapshot.objects.filter(candidate=suggestion.candidate).first()
    if (
        suggestion.recheck_required
        or suggestion.status == "IGNORED"
        or suggestion.candidate.status == "IGNORED"
        or suggestion.candidate.url != checks["video_url"]
        or timezone.datetime.fromisoformat(checks["expires_at"]) <= timezone.now()
        or (timezone.localdate() - calendar_date.fromisoformat(checks["logo_checked_on"])).days > 30
        or suggestion.revision != checks["expected_revision"]
        or not snapshot
        or not snapshot.available
        or snapshot.expires_at <= timezone.now()
        or hashlib.sha256(json.dumps(snapshot.payload, sort_keys=True).encode()).hexdigest()
        != checks["snapshot_digest"]
        or copy_digest(entry) != checks["copy_digest"]
        or (timezone.localdate() - calendar_date.fromisoformat(checks["checked_on"])).days > 7
    ):
        raise ValidationError(
            "검토 묶음의 원문·기업 소개·검수 내용이 바뀌거나 확인 기간이 지났습니다. 현재 자료로 다시 검토해 주세요."
        )
    logo = CompanyLogoCandidate.objects.filter(pk=record.logo_candidate_id, entry=entry).first()
    current = CompanyDirectoryLogo.objects.filter(entry=entry).first()
    review = logo.reviews.filter(pk=logo.approved_review).first() if logo else None
    if (
        not logo
        or logo.status != "APPLIED"
        or not current
        or not review
        or current.version != logo.applied_version
        or hashlib.sha256(bytes(current.content)).hexdigest() != checks["logo_sha256"]
        or review.content_sha256 != checks["logo_sha256"]
        or review.rights_status != "REVIEWED"
        or review.source_url != checks["logo_source_url"]
        or review.source_page_url != checks["logo_source_page"]
        or review.usage_conditions != checks["logo_usage_conditions"]
        or review.rights_basis != checks["logo_rights_basis"]
    ):
        raise ValidationError("검토 묶음의 공식 로고를 별도 승인·적용한 후 공개해 주세요.")
