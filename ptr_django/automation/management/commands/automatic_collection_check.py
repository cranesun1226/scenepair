"""자동 수집을 켠 릴리스의 기술 설정만 검사한다. 외부 API는 호출하지 않는다."""

import io
import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from automation.collection import require_manager


class Command(BaseCommand):
    help = "자동 수집 활성화 설정과 담당자 권한을 비밀값 없이 확인합니다."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--schema-compatible", action="store_true")

    def handle(self, *args, **options):
        if options["schema_compatible"]:
            call_command("official_source_check", schema_compatible=True, stdout=io.StringIO())
        if not settings.ADVERTISER_AUTOMATIC_ENABLED:
            self.stdout.write("automatic-disabled")
            return
        if not settings.ADVERTISER_RESEARCH_ENABLED or len(settings.ADVERTISER_RESEARCH_TOKEN) < 32:
            raise CommandError("자동 수집의 내부 API 설정을 확인해 주세요.")
        if not os.getenv("YOUTUBE_API_KEY") or not os.getenv("RESEARCH_OPENAI_API_KEY"):
            raise CommandError("자동 수집의 외부 API 키 설정을 확인해 주세요.")
        if os.getenv("RESEARCH_LLM_APPROVED", "false").lower() != "true":
            raise CommandError("YouTube LLM source processing must be configured.")
        actor = (
            get_user_model()
            .objects.filter(pk=settings.ADVERTISER_AUTOMATIC_ACTOR_ID, is_active=True)
            .first()
        )
        if actor is None:
            raise CommandError("자동 수집 담당자를 확인해 주세요.")
        try:
            require_manager(actor)
        except PermissionDenied:
            raise CommandError("자동 수집 담당자의 운영 권한을 확인해 주세요.") from None
        self.stdout.write("automatic-collector-v3")
