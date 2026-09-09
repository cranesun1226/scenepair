import time

from django.core.management.base import BaseCommand

from accounts.services.jobs import cleanup_expired_records, lease_due_job, process_job


class Command(BaseCommand):
    help = "카카오 연결 해제와 계정 정보 정리 작업을 처리합니다."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true", help="30초마다 계속 처리합니다.")
        parser.add_argument("--limit", type=int, default=20)

    def handle(self, *args, **options):
        while True:
            processed = 0
            for _ in range(max(options["limit"], 1)):
                job_id = lease_due_job()
                if not job_id:
                    break
                process_job(job_id)
                processed += 1
            cleanup_expired_records()
            if not options["loop"]:
                self.stdout.write(self.style.SUCCESS(f"계정 작업 {processed}건을 확인했습니다."))
                return
            time.sleep(30)
