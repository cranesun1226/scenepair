"""법률 동의, 공개 정보, 사업자 검증과 출시 중지를 서비스 계층에서 강제한다."""

import hashlib
import json
import re

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .content import CONTENT, DOCUMENTS, POLICY_HASH, REQUIRED
from .models import BusinessVerification, LegalAcceptance, ReleaseApproval

PROCESSOR_FIELDS = (
    "name",
    "role",
    "country",
    "items",
    "purpose",
    "retention",
    "basis",
    "contact",
    "transfer_time",
    "transfer_method",
    "refusal",
)


def processor_complete(value):
    return isinstance(value, dict) and all(
        isinstance(value.get(key), str) and value[key].strip() for key in PROCESSOR_FIELDS
    )


def registration_number(value):
    digits = re.sub(r"[ -]", "", str(value or ""))
    if not re.fullmatch(r"[0-9]{10}", digits):
        raise ValidationError("사업자등록번호 10자리를 확인해 주세요.")
    nums = [int(n) for n in digits]
    total = sum(a * b for a, b in zip(nums[:9], (1, 3, 7, 1, 3, 7, 1, 3, 5))) + nums[8] * 5 // 10
    if (10 - total % 10) % 10 != nums[9]:
        raise ValidationError("사업자등록번호를 확인해 주세요.")
    return digits


def identity_hash(business, verification):
    return hashlib.sha256(
        json.dumps(
            [
                business.name,
                verification.registration_number,
                verification.registered_representative,
            ],
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()


def business_verified(business):
    proof = (
        BusinessVerification.objects.select_related("business").filter(business=business).first()
    )
    if proof is None:
        return False
    return bool(
        proof.business.verified
        and proof.verified_at
        and proof.verified_by_id
        and proof.evidence.strip()
        and proof.identity_hash == identity_hash(proof.business, proof)
    )


def business_verification_data(business):
    try:
        proof = business.legal_verification
    except BusinessVerification.DoesNotExist:
        return {"registration_number": "", "registered_representative": "", "verified": False}
    return {
        "registration_number": proof.registration_number,
        "registered_representative": proof.registered_representative,
        "verified": business_verified(business),
        "verified_at": proof.verified_at,
    }


def latest_acceptance(user, document):
    if not user or not user.is_authenticated:
        return None
    return (
        LegalAcceptance.objects.filter(user=user, document=document)
        .order_by("-created_at", "-id")
        .first()
    )


def accepted(user, document):
    row = latest_acceptance(user, document)
    doc = DOCUMENTS[document]
    return bool(
        row and row.accepted and row.version == doc["version"] and row.content_hash == doc["hash"]
    )


def validate_acceptances(data, required=()):
    if not isinstance(data, dict):
        raise ValidationError("문서 수락 정보를 확인해 주세요.")
    result = {}
    for key, value in data.items():
        if key not in (*REQUIRED, "analytics") or not isinstance(value, dict):
            raise ValidationError("동의 항목을 확인해 주세요.")
        doc = DOCUMENTS[key]
        if value.get("version") != doc["version"] or value.get("hash") != doc["hash"]:
            raise ValidationError("변경된 문서를 다시 확인해 주세요.")
        if type(value.get("accepted")) is not bool:
            raise ValidationError("수락 여부를 확인해 주세요.")
        result[key] = value
    if any(key not in result or not result[key]["accepted"] for key in required):
        raise ValidationError("이용약관 수락과 만 14세 이상 확인이 필요합니다.")
    return result


@transaction.atomic
def save_acceptances(user, data, required=()):
    get_user_model().objects.select_for_update().get(pk=user.pk)
    values = validate_acceptances(data, required)
    for key, value in values.items():
        row = latest_acceptance(user, key)
        if row and (row.version, row.content_hash, row.accepted) == (
            value["version"],
            value["hash"],
            value["accepted"],
        ):
            continue
        LegalAcceptance.objects.create(
            user=user,
            document=key,
            version=value["version"],
            content_hash=value["hash"],
            accepted=value["accepted"],
        )
    return legal_state(user)


def approval_valid(kind, *, scope_token=None):
    approvals = ReleaseApproval.objects.filter(
        kind=kind,
        decision=ReleaseApproval.Decision.SATISFIED,
        policy_hash=POLICY_HASH,
        approved_at__lte=timezone.now(),
        revoked_at__isnull=True,
        reviewed_by__isnull=False,
        evidence_reference__regex=r"\S",
        scope__regex=r"\S",
    ).exclude(expires_at__lte=timezone.now())
    if scope_token:
        approvals = approvals.filter(
            scope__regex=r"(^|\n)[ \t]*" + re.escape(scope_token) + r"[ \t]*(\n|$)"
        )
    return approvals.exists()


def analytics_allowed(user):
    return bool(
        settings.PRODUCT_ANALYTICS_ENABLED
        and accepted(user, "analytics")
        and all(accepted(user, key) for key in REQUIRED)
        and approval_valid(ReleaseApproval.Kind.PRIVACY)
        and any(
            processor_complete(p) and p["name"].lower() == "posthog" for p in CONTENT["processors"]
        )
    )


def legal_state(user):
    rows = (
        LegalAcceptance.objects.filter(user=user)
        .order_by("document", "-created_at", "-id")
        .distinct("document")
        if user and user.is_authenticated
        else []
    )
    current = {
        row.document
        for row in rows
        if row.document in DOCUMENTS
        and row.accepted
        and row.version == DOCUMENTS[row.document]["version"]
        and row.content_hash == DOCUMENTS[row.document]["hash"]
    }
    allowed = (
        settings.PRODUCT_ANALYTICS_ENABLED
        and "analytics" in current
        and set(REQUIRED).issubset(current)
        and approval_valid(ReleaseApproval.Kind.PRIVACY)
        and any(
            processor_complete(p) and p["name"].lower() == "posthog" for p in CONTENT["processors"]
        )
    )
    return {
        "required": [key for key in REQUIRED if key not in current],
        "analytics_consent": "analytics" in current,
        "analytics_allowed": bool(allowed),
        "documents": {
            key: {"version": doc["version"], "hash": doc["hash"]} for key, doc in DOCUMENTS.items()
        },
    }


def require_member_legal(user):
    if any(not accepted(user, key) for key in REQUIRED):
        raise ValidationError("최신 이용약관 수락과 만 14세 이상 확인을 완료해 주세요.")


def require_business_legal(business):
    require_member_legal(business.user)
    if not business_verified(business):
        raise ValidationError(
            "사업자등록번호와 등록상 대표자·권한 확인을 완료한 뒤 구매·협업 확정을 이용해 주세요."
        )


def readiness_issues():
    issues = []
    if CONTENT["product"] != {
        "credit_price": 1000,
        "currency": "KRW",
        "vat_included": True,
        "access_hours": 168,
        "credits_expire": False,
    }:
        issues.append("공개 상품과 실제 과금 계약 일치")
    operator = CONTENT["operator"]
    for key in (
        "name",
        "representative",
        "registration_number",
        "address",
        "phone",
        "email",
        "commerce_number",
        "commerce_lookup_url",
        "hosting_provider",
        "privacy_officer",
    ):
        if not operator.get(key):
            issues.append("사업자 공개 정보: " + key)
    try:
        registration_number(operator.get("registration_number"))
    except ValidationError:
        issues.append("사업자등록번호 형식")
    for key, doc in DOCUMENTS.items():
        payload = {k: v for k, v in doc.items() if k != "hash"}
        digest = hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
                "utf-8"
            )
        ).hexdigest()
        if digest != doc.get("hash") or not doc.get("version"):
            issues.append("문서 지문: " + key)
    if not CONTENT["processors"] or any(not processor_complete(p) for p in CONTENT["processors"]):
        issues.append("실제 처리 업체·국외이전 목록 확인")
    for kind in ReleaseApproval.Kind:
        if not approval_valid(kind):
            issues.append("승인 근거: " + kind.label)
    if settings.TOSS_MODE != "live":
        issues.append("TOSS_MODE=live")
    if not settings.TOSS_CLIENT_KEY.startswith("live_") or not settings.TOSS_SECRET_KEY.startswith(
        "live_"
    ):
        issues.append("Toss 실결제 키")
    if not settings.ADVERTISER_MONETIZATION_ENABLED or not settings.PAYMENTS_WRITE_ENABLED:
        issues.append("신규 유료 구매 설정")
    return issues


def require_live_readiness():
    if settings.TOSS_MODE == "live" and readiness_issues():
        from billing.errors import BillingError

        raise BillingError(
            "BUSINESS_NOT_READY",
            "사업자·상품 승인 확인이 끝나기 전에는 신규 결제를 이용할 수 없습니다.",
            503,
        )


def validate_purchase(data):
    doc = DOCUMENTS["purchase"]
    if (
        not isinstance(data, dict)
        or data.get("version") != doc["version"]
        or data.get("hash") != doc["hash"]
        or data.get("immediate_supply") is not True
    ):
        raise ValidationError("현재 상품 범위·비용·즉시 공급·환불 조건을 다시 확인해 주세요.")
