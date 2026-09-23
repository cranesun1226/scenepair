"""읽기 전용 집계 캐시의 무효화. 상태 전이 저장 직후 해당 키만 지운다."""

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver


@receiver(post_save, sender="matching.MatchOffer")
@receiver(post_delete, sender="matching.MatchOffer")
def invalidate_offer_reputation(sender, instance, **kwargs):
    from .services import invalidate_creator_reputation

    invalidate_creator_reputation(instance.channel_id)


@receiver(post_save, sender="matching.Campaign")
@receiver(post_delete, sender="matching.Campaign")
def invalidate_campaign_reputation(sender, instance, **kwargs):
    from .services import invalidate_business_reputation

    invalidate_business_reputation(instance.business_id)
