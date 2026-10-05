from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "수집 기능·스키마 호환 상태를 비밀값 없이 출력합니다."

    def add_arguments(self, parser):
        parser.add_argument("--enabled", action="store_true")
        parser.add_argument("--policy", action="store_true")
        parser.add_argument("--purpose-guard", action="store_true")

    def handle(self, *args, **options):
        if options["purpose_guard"]:
            from compliance.advertiser_policy import PURPOSE_GUARD_CAPABILITY

            self.stdout.write(PURPOSE_GUARD_CAPABILITY)
            return
        if options["policy"]:
            from automation.ppl_policy import POLICY_VERSION

            self.stdout.write(str(POLICY_VERSION))
            return
        self.stdout.write(
            ("enabled" if settings.ADVERTISER_RESEARCH_ENABLED else "disabled")
            if options["enabled"]
            else "advertiser-research-v1"
        )
