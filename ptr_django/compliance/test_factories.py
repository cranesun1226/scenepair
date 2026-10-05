"""회귀 검사의 정상 가입·사업자 심사·정보 제공 증빙. 운영 코드에 우회 플래그를 두지 않는다."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

from creators.models import OAuthGrant

from .content import DOCUMENTS, POLICY_HASH
from .models import BusinessVerification, ReleaseApproval, SharingGrant
from .services import identity_hash, save_acceptances


def legal_payload():
    return {
        key: {
            "version": DOCUMENTS[key]["version"],
            "hash": DOCUMENTS[key]["hash"],
            "accepted": True,
        }
        for key in ("terms", "age")
    }


def purchase_payload():
    doc = DOCUMENTS["purchase"]
    return {"version": doc["version"], "hash": doc["hash"], "immediate_supply": True}


def youtube_payload():
    doc = DOCUMENTS["privacy"]
    return {"consent": "yes", "privacy_version": doc["version"], "privacy_hash": doc["hash"]}


def member(user):
    save_acceptances(user, legal_payload(), ("terms", "age"))
    return user


def verified(business):
    from matching.test_factories import business_logo

    business_logo(business)
    member(business.user)
    reviewer, _ = get_user_model().objects.get_or_create(
        username="compliance-test-reviewer", defaults={"is_staff": True}
    )
    proof, _ = BusinessVerification.objects.get_or_create(
        business=business,
        defaults={"registration_number": "6223301831", "registered_representative": "합성 대표자"},
    )
    proof.evidence, proof.verified_by, proof.verified_at = (
        "격리 검사 합성 검증 근거",
        reviewer,
        timezone.now(),
    )
    proof.verified_name, proof.identity_hash = business.name, identity_hash(business, proof)
    proof.save()
    return business


def share(channel, business=None, scopes=None):
    if business:
        verified(business)
    reviewer, _ = get_user_model().objects.get_or_create(
        username="compliance-test-reviewer", defaults={"is_staff": True}
    )
    ReleaseApproval.objects.update_or_create(
        kind="YOUTUBE",
        defaults={
            "policy_hash": POLICY_HASH,
            "decision": ReleaseApproval.Decision.SATISFIED,
            "evidence_reference": "isolated-test-only",
            "scope": (
                ReleaseApproval.objects.filter(kind="YOUTUBE")
                .values_list("scope", flat=True)
                .first()
                or "합성 검사 정보 제공"
            ),
            "approved_at": timezone.now(),
            "reviewed_by": reviewer,
        },
    )
    if channel.grant_id is None:
        channel.grant = OAuthGrant.objects.create(
            user=channel.user,
            subject="synthetic-" + str(channel.pk),
            scopes=["https://www.googleapis.com/auth/yt-analytics.readonly"],
            access_encrypted="synthetic",
            expires_at=timezone.now() + timedelta(hours=1),
        )
        channel.save(update_fields=["grant"])
    doc = DOCUMENTS["privacy"]
    return SharingGrant.objects.create(
        channel=channel,
        recipient=business,
        all_verified_businesses=business is None,
        scopes=scopes or ["summary", "audience", "countries", "target_metrics"],
        document_version=doc["version"],
        content_hash=doc["hash"],
        expires_at=timezone.now() + timedelta(days=30),
    )


def advertiser_derivation(test_case):
    """격리 회귀 검사 전용 목적별 승인. 실제 제공자 승인 증거가 아니다."""
    from django.test import override_settings

    from .advertiser_policy import ADVERTISER_SCOPE

    test_case.enterContext(
        override_settings(
            YOUTUBE_DERIVED_TERMS_ACCEPTED=True, YOUTUBE_ADVERTISER_DERIVATION_APPROVED=True
        )
    )
    reviewer, _ = get_user_model().objects.get_or_create(
        username="compliance-test-reviewer", defaults={"is_staff": True}
    )
    ReleaseApproval.objects.update_or_create(
        kind="YOUTUBE",
        defaults={
            "policy_hash": POLICY_HASH,
            "decision": ReleaseApproval.Decision.SATISFIED,
            "evidence_reference": "synthetic-advertiser-test-only",
            "scope": ADVERTISER_SCOPE,
            "approved_at": timezone.now(),
            "reviewed_by": reviewer,
            "expires_at": None,
            "revoked_at": None,
        },
    )
