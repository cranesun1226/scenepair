from django.core.management.base import BaseCommand

from matching.discovery_summary import refresh_summaries


class Command(BaseCommand):
    help = "요청 경로에서 분리된 탐색 숫자 읽기 모델을 미리 계산한다"

    def handle(self, *args, **options):
        self.stdout.write(f"Refreshed summary scopes: {refresh_summaries(force=True)}")
