from django.conf import settings
from rest_framework.throttling import AnonRateThrottle


class PublicThrottle(AnonRateThrottle):
    scope = "public"


class SubmissionThrottle(PublicThrottle):
    scope = "submission"

    def get_cache_key(self, request, view):
        if settings.ADVERTISER_KAKAO_ENABLED:
            return None
        return super().get_cache_key(request, view)
