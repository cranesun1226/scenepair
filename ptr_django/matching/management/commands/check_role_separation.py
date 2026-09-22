"""역할별 계정 분리 불변식을 점검한다. 위반이 있으면 JSON 보고 후 실패한다."""

import json

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from accounts.models import KakaoIdentity


class Command(BaseCommand):
    help = "활성 User의 역할 혼합과 광고주의 카카오 연결을 점검합니다."

    def handle(self, *args, **options):
        mixed = sorted(
            get_user_model()
            .objects.filter(
                is_active=True,
                creatorprofile__isnull=False,
                businessaccount__isnull=False,
            )
            .values_list("pk", flat=True)
        )
        business_kakao = sorted(
            KakaoIdentity.objects.filter(
                linked=True,
                user__is_active=True,
                user__businessaccount__isnull=False,
            ).values_list("user_id", flat=True)
        )
        self.stdout.write(
            json.dumps({"mixed_role_users": mixed, "business_kakao_links": business_kakao})
        )
        if mixed or business_kakao:
            raise CommandError(f"역할 분리 위반: 혼합 {mixed}, 광고주 카카오 {business_kakao}")
