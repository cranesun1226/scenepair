"""광고주·채널 단위 제안과 실제 연락을 잠금·권한·동의로 처리한다."""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .collaboration_state import is_closed_offer
from .constants import APPLICATION_REVIEW_DAYS
from .models import CompanyDirectoryEntry, MatchOffer, OperationLog, OutreachRecord


def approved_business(advertiser):
    business = advertiser.linked_business
    return business if business and business.verified and business.user.is_active else None


def require_collaboration_member(offer):
    if not approved_business(offer.advertiser):
        raise ValidationError("기업 확인이 완료되면 협업 조건을 확정할 수 있습니다.")


def deliver_to_member(offer):
    from .services import notify

    business = approved_business(offer.advertiser)
    if not business or is_closed_offer(offer) or offer.delivered_at:
        return False
    offer.delivered_at = timezone.now()
    offer.expires_at = offer.delivered_at + timedelta(days=APPLICATION_REVIEW_DAYS)
    offer.save(update_fields=["delivered_at", "expires_at", "updated_at"])
    notify(
        business.user,
        "business",
        "새 역제안이 도착했습니다. 제안 내용과 대화를 확인해 주세요.",
        target=f"offer:{offer.pk}",
    )
    return True


def expire_pending(advertiser, channel):
    """worker 실행 전에 도착한 새 제안도 종료된 행을 재사용하지 않는다."""
    MatchOffer.objects.filter(
        advertiser=advertiser,
        channel=channel,
        closed_at=None,
        status__in=["APPLIED", "SENT", "COUNTER", "INTERESTED"],
        expires_at__lte=timezone.now(),
    ).update(status="EXPIRED", closed_at=timezone.now(), updated_at=timezone.now())


@transaction.atomic
def record_outreach(actor, offer_id=None, advertiser_id=None, **data):
    from .directory_services import require_directory_manager

    require_directory_manager(actor)
    if offer_id:
        candidate = MatchOffer.objects.get(pk=offer_id)
        if advertiser_id and str(advertiser_id) != str(candidate.advertiser_id):
            raise ValidationError("기업과 제안이 일치하지 않습니다.")
        advertiser_id = candidate.advertiser_id
    advertiser = CompanyDirectoryEntry.objects.select_for_update().get(pk=advertiser_id)
    offer = MatchOffer.objects.select_for_update().get(pk=offer_id) if offer_id else None
    key = data.pop("client_key", None)
    if key:
        existing = OutreachRecord.objects.filter(client_key=key).first()
        if existing:
            if (
                existing.offer_id != (offer.pk if offer else None)
                or existing.advertiser_id != advertiser.pk
            ):
                raise ValidationError("다른 연락 기록에서 사용한 요청 키입니다.")
            return existing
    if offer and is_closed_offer(offer):
        raise ValidationError("종료된 제안에는 연락 기록을 추가할 수 없습니다.")
    if offer and not offer.delivery_consented_at:
        raise ValidationError("기업 전달 동의가 없는 제안입니다.")
    record = OutreachRecord(advertiser=advertiser, offer=offer, recorded_by=actor, **data)
    if key:
        record.client_key = key
    record.full_clean()
    validate_outreach(record, offer)
    record.save()
    if not offer:
        OperationLog.objects.create(
            actor=actor, directory_entry=advertiser, action="기업 연락 기록"
        )
        return record
    fields = ["updated_at"]
    if record.delivered_at and not offer.delivered_at:
        offer.delivered_at = record.delivered_at
        offer.expires_at = record.delivered_at + timedelta(days=APPLICATION_REVIEW_DAYS)
        fields += ["delivered_at", "expires_at"]
    if record.responded_at:
        offer.responded_at = record.responded_at
        fields.append("responded_at")
    offer.operator = actor
    offer.next_update_at = record.next_contact_at
    fields += ["operator", "next_update_at"]
    offer.save(update_fields=fields)
    OperationLog.objects.create(
        actor=actor, directory_entry=offer.advertiser, offer=offer, action="기업 연락 기록"
    )
    # 공개 안내에는 연락처·회신 원문을 포함하지 않는다.
    from . import rooms
    from .services import notify

    label = (
        "기업 응답을 확인했습니다."
        if record.responded_at
        else "기업에 제안 전달을 완료했습니다."
        if record.delivered_at
        else "기업 연락을 준비하고 있습니다."
    )
    rooms.record(offer, label)
    notify(offer.channel.user, "creator", label, target=f"offer:{offer.pk}")
    return record


def validate_outreach(record, offer=None):
    """폼과 잠금 후 저장이 같은 실제 연락 시각·동의 조건을 확인한다."""
    if offer and (is_closed_offer(offer) or not offer.delivery_consented_at):
        raise ValidationError("진행 중이고 기업 전달에 동의한 제안을 선택해 주세요.")
    now = timezone.now()
    if any(value and value > now for value in [record.delivered_at, record.responded_at]):
        raise ValidationError("전달·회신 시각은 현재보다 늦을 수 없습니다.")
    delivered = (offer.delivered_at if offer else None) or record.delivered_at
    if record.responded_at and not delivered:
        raise ValidationError("기업에 전달한 뒤 회신을 기록해 주세요.")
    if record.responded_at and record.responded_at < delivered:
        raise ValidationError("회신 시각은 전달 시각 이후여야 합니다.")
