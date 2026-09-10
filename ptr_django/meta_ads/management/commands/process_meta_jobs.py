import time

from django.core.management.base import BaseCommand

from meta_ads.services.sync import lease_due_job, process_job, schedule_due_jobs


class Command(BaseCommand):
    help = "대기 중인 Meta 광고 동기화 작업을 처리합니다."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true")

    def handle(self, *args, **options):
        while True:
            schedule_due_jobs()
            leased = lease_due_job()
            if leased:
                process_job(*leased)
            elif not options["loop"]:
                break
            else:
                time.sleep(15)
