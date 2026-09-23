"""백업 후 거래 기록이 없는 기존 Google 계정만 초기화한다."""

import json

from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import KakaoIdentity
from creators import google
from creators.models import Channel, OAuthGrant
from matching.models import BusinessAccount, MatchOffer


class Command(BaseCommand):
    help = "기존 Google 계정의 초기화 계획을 확인하고 백업 후 적용합니다."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--backup-confirmed", action="store_true")

    def handle(self, *args, **options):
        users = (
            get_user_model()
            .objects.filter(
                username__startswith="google_",
                is_staff=False,
                is_superuser=False,
                is_active=False,
            )
            .exclude(pk__in=KakaoIdentity.objects.values("user_id"))
        )
        ids = list(users.values_list("pk", flat=True))
        protected = (
            BusinessAccount.objects.filter(user_id__in=ids).exists()
            or MatchOffer.objects.filter(channel__user_id__in=ids).exists()
        )
        plan = {
            "legacy_users": len(ids),
            "channels": Channel.objects.filter(user_id__in=ids).count(),
            "protected_records": protected,
        }
        self.stdout.write(json.dumps(plan))
        if not options["apply"]:
            return
        if not options["backup_confirmed"]:
            raise CommandError("검증한 DB 백업이 필요합니다. --backup-confirmed를 지정해 주세요.")
        if protected:
            raise CommandError("광고주·제안 기록이 있는 계정은 자동 초기화하지 않습니다.")
        with transaction.atomic():
            list(users.select_for_update())
            grants = OAuthGrant.objects.select_for_update().filter(user_id__in=ids)
            # 승인 철회 실패 시 계정·토큰을 삭제하지 않아 재시도할 수 있다.
            for grant in grants:
                if grant.access_encrypted or grant.refresh_encrypted:
                    try:
                        google.revoke(grant)
                    except google.ProviderError:
                        raise CommandError(
                            "YouTube 승인 철회를 완료하지 못했습니다. 초기화를 중단합니다."
                        ) from None
            for session in Session.objects.all().iterator():
                if str(session.get_decoded().get("_auth_user_id", "")) in {str(pk) for pk in ids}:
                    session.delete()
            users.delete()
        self.stdout.write("기존 Google 계정과 연결 데이터 초기화를 완료했습니다.")
