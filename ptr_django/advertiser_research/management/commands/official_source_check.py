from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "실제 배포 슬롯이 공식 검수 v1 코드를 지원하는지 표시합니다. 공개 승인이나 rollback 허가가 아닙니다."

    def add_arguments(self, parser):
        parser.add_argument("--compatible", action="store_true", required=True)

    def handle(self, *args, **options):
        self.stdout.write("official-review-v1")
