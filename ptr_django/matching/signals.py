"""읽기 전용 집계 캐시의 무효화. 상태 전이 저장 직후 해당 키만 지운다."""

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver


@receiver(post_save, sender="matching.Message")
def signal_committed_message(sender, instance, **kwargs):
    from .room_events import signal_after_commit

    signal_after_commit(instance.offer_id, using=kwargs.get("using"))


@receiver(post_save, sender="matching.MatchOffer")
@receiver(post_delete, sender="matching.MatchOffer")
def invalidate_offer_reputation(sender, instance, **kwargs):
    from .room_events import signal_after_commit
    from .services import invalidate_creator_reputation

    signal_after_commit(instance.pk, using=kwargs.get("using"))
    invalidate_creator_reputation(instance.channel_id)
    from .models import CompanyDirectoryEntry
    from .services import invalidate_business_reputation

    business_id = (
        CompanyDirectoryEntry.objects.filter(pk=instance.advertiser_id)
        .values_list("linked_business_id", flat=True)
        .first()
    )
    invalidate_business_reputation(business_id)


@receiver(post_save, sender="matching.CollaborationPrice")
def register_priced_profile(sender, instance, **kwargs):
    """조건 등록 시 최초 등록 기록을 보존한다. 가격 변경·수집 중단으로 지우지 않는다."""
    from django.utils import timezone

    from .models import CollaborationProfile

    CollaborationProfile.objects.filter(
        pk=instance.profile_id, onboarded_at=None, consented_at__isnull=False
    ).update(onboarded_at=timezone.now())
