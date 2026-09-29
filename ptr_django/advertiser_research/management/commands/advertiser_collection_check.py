from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "수집 기능·스키마 호환 상태를 비밀값 없이 출력합니다."

    def add_arguments(self, parser):
        parser.add_argument("--enabled", action="store_true")

    def handle(self, *args, **options):
        self.stdout.write(("enabled" if settings.ADVERTISER_RESEARCH_ENABLED else "disabled") if options["enabled"] else "advertiser-research-v1")
