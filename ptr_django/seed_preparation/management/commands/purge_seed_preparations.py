from django.core.management.base import BaseCommand

from seed_preparation.retention import purge_due_preparations


class Command(BaseCommand):
    help = "휴지통에서 30일이 지난 광고 내용을 영구 삭제하고 파일 삭제를 예약합니다."

    def handle(self, *args, **options):
        count = purge_due_preparations()
        self.stdout.write(self.style.SUCCESS(f"휴지통 광고 내용 정리 완료 · {count}건"))
