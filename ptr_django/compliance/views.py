import hashlib
import json
import re
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.urls import path
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from accounts.views import account_api, body
from creators.models import Channel
from matching.models import BusinessAccount

from .content import DOCUMENTS, public_content
from .models import BusinessVerification, SharingGrant, SupplyPurchase, SupportCase
from .services import identity_hash, legal_state, save_acceptances


@require_GET
def legal(request):
    return JsonResponse(public_content())


@require_GET
def revision(request, document, version):
    from .models import LegalDocumentRevision

    row = LegalDocumentRevision.objects.filter(document=document, version=version).first()
    if row:
        content = json.loads(
            re.sub(
                r"(?: / )?01[016789][- ]?\d{3,4}[- ]?\d{4}",
                "",
                json.dumps(row.content, ensure_ascii=False),
            )
        )
        if content != row.content:
            content["hash"] = hashlib.sha256(
                json.dumps(
                    {k: v for k, v in content.items() if k != "hash"},
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode()
            ).hexdigest()
        return JsonResponse(content)
    if document in DOCUMENTS and version == DOCUMENTS[document]["version"]:
        return JsonResponse(DOCUMENTS[document])
    return JsonResponse({"error": "NOT_FOUND"}, status=404)


@account_api()
@require_http_methods(["GET", "POST"])
def acceptances(request):
    if request.method == "POST":
        return JsonResponse(save_acceptances(request.user, body(request).get("documents")))
    return JsonResponse(legal_state(request.user))


@account_api()
@require_POST
def support(request):
    data = body(request)
    if (
        data.get("kind") not in SupportCase.Kind.values
        or not isinstance(data.get("reason"), str)
        or not 1 <= len(data["reason"].strip()) <= 3000
    ):
        raise ValidationError("요청 유형과 내용을 확인해 주세요.")
    if (
        SupportCase.objects.filter(
            user=request.user, created_at__gt=timezone.now() - timedelta(hours=1)
        ).count()
        >= 10
    ):
        raise ValidationError("요청이 이미 접수되었습니다. 고객지원 이메일로 문의해 주세요.")
    case = SupportCase.objects.create(
        user=request.user,
        kind=data["kind"],
        reason=data["reason"].strip(),
        due_at=timezone.now() + timedelta(days=10 if data["kind"] == "PRIVACY" else 3),
    )
    return JsonResponse({"id": str(case.pk), "due_at": case.due_at}, status=201)


@account_api()
@require_http_methods(["GET", "POST"])
@transaction.atomic
def sharing(request, channel_id):
    channel = Channel.objects.select_for_update().filter(pk=channel_id, user=request.user).first()
    if channel is None:
        return JsonResponse({"error": "NOT_FOUND"}, status=404)
    if request.method == "GET":
        doc = DOCUMENTS["privacy"]
        grants = SharingGrant.objects.filter(
            channel=channel,
            revoked_at__isnull=True,
            expires_at__gt=timezone.now(),
            document_version=doc["version"],
            content_hash=doc["hash"],
        ).select_related("recipient__directory_entry")
        return JsonResponse(
            {
                "grants": [
                    {
                        "all_verified_businesses": r.all_verified_businesses,
                        "recipient": str(r.recipient.directory_entry.pk)
                        if r.recipient_id and hasattr(r.recipient, "directory_entry")
                        else None,
                        "scopes": r.scopes,
                        "expires_at": r.expires_at,
                        "version": r.document_version,
                        "hash": r.content_hash,
                    }
                    for r in grants
                ]
            }
        )
    data = body(request)
    if data.get("revoke") is True:
        SharingGrant.objects.filter(channel=channel, revoked_at__isnull=True).update(
            revoked_at=timezone.now()
        )
        return JsonResponse({"ok": True})
    from .services import require_member_legal

    require_member_legal(request.user)
    doc = DOCUMENTS["privacy"]
    if (
        data.get("version") != doc["version"]
        or data.get("hash") != doc["hash"]
        or data.get("accepted") is not True
    ):
        raise ValidationError("비공개 분석 제공의 항목·수신 대상·기간을 확인해 주세요.")
    scopes = data.get("scopes")
    if (
        not isinstance(scopes, list)
        or not scopes
        or any(s not in ("summary", "audience", "countries", "target_metrics") for s in scopes)
    ):
        raise ValidationError("제공할 분석 항목을 확인해 주세요.")
    recipients = data.get("recipients", [])
    import uuid

    if isinstance(recipients, list):
        try:
            recipients = [uuid.UUID(value) for value in recipients]
        except (ValueError, TypeError, AttributeError):
            raise ValidationError("제공 대상 광고주를 확인해 주세요.") from None
    all_verified = data.get("all_verified_businesses") is True
    if all_verified or not isinstance(recipients, list) or not recipients or len(recipients) > 100:
        raise ValidationError(
            "실제 제공 대상 광고주를 개별 선택해 주세요. 한 번에 최대 100곳을 허용할 수 있습니다."
        )
    if type(data.get("days")) is not int or not 1 <= data["days"] <= 365:
        raise ValidationError("제공 허용 기간은 1~365일로 입력해 주세요.")
    SharingGrant.objects.filter(channel=channel, revoked_at__isnull=True).update(
        revoked_at=timezone.now()
    )
    businesses = list(
        BusinessAccount.objects.filter(directory_entry__pk__in=recipients).select_related(
            "legal_verification"
        )
    )
    if len(businesses) != len(set(recipients)):
        raise ValidationError("제공 대상 광고주를 확인해 주세요.")
    if any(
        not b.verified
        or not hasattr(b, "legal_verification")
        or not proof_valid(b.legal_verification, b)
        for b in businesses
    ):
        raise ValidationError("검증 완료된 광고주만 제공 대상으로 선택할 수 있습니다.")
    from matching.audience import current_consent_version
    from matching.models import CollaborationProfile

    CollaborationProfile.objects.filter(channel=channel).update(
        analytics_consent_version=current_consent_version(), analytics_consented_at=timezone.now()
    )
    SharingGrant.objects.bulk_create(
        [
            SharingGrant(
                channel=channel,
                recipient=business,
                all_verified_businesses=all_verified,
                scopes=list(dict.fromkeys(scopes)),
                document_version=doc["version"],
                content_hash=doc["hash"],
                expires_at=timezone.now() + timedelta(days=data["days"]),
            )
            for business in ([None] if all_verified else businesses)
        ]
    )
    return JsonResponse({"ok": True})


@account_api()
@require_GET
def recipients(request):
    proofs = BusinessVerification.objects.filter(
        business__directory_entry__isnull=False,
        verified_at__isnull=False,
        verified_by__isnull=False,
    ).select_related("business__directory_entry")[:500]
    return JsonResponse(
        {
            "recipients": [
                {"id": str(p.business.directory_entry.pk), "name": p.business.name}
                for p in proofs
                if p.business.verified and proof_valid(p, p.business)
            ]
        }
    )


def proof_valid(proof, business):
    return bool(
        proof.verified_at
        and proof.verified_by_id
        and proof.evidence.strip()
        and proof.identity_hash == identity_hash(business, proof)
    )


@account_api()
@require_GET
def supplies(request):
    from matching.discovery import parse_optional_int

    offset = parse_optional_int(request.GET.get("offset"), "내역 시작 위치") or 0
    if offset > 1000000000:
        raise ValidationError("내역 시작 위치를 확인해 주세요.")
    rows = list(
        SupplyPurchase.objects.filter(order__wallet__business__user=request.user).order_by(
            "-starts_at", "-pk"
        )[offset : offset + 101]
    )
    return JsonResponse(
        {
            "next_offset": offset + 100 if len(rows) > 100 else None,
            "supplies": [
                {
                    "id": str(r.pk),
                    "order_id": str(r.order_id),
                    "channel_id": str(r.channel_id),
                    "amount": 1000,
                    "starts_at": r.starts_at,
                    "expires_at": r.expires_at,
                    "purchase_version": r.document_version,
                    "purchase_hash": r.content_hash,
                    "terms_version": r.terms_version,
                }
                for r in rows[:100]
            ],
        }
    )


urlpatterns = [
    path("legal/", legal),
    path("legal/documents/<slug:document>/<slug:version>/", revision),
    path("account/legal-acceptances/", acceptances),
    path("account/support-cases/", support),
    path("account/data-sharing/<uuid:channel_id>/", sharing),
    path("account/data-sharing-recipients/", recipients),
    path("account/supply-purchases/", supplies),
]
