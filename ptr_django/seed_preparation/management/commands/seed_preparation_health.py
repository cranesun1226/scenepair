import json
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db.models import Count
from django.utils import timezone

from creative_agent.models import CreativeJob, CreativeRun
from seed_preparation.models import SeedPreparation, SeedReview
from seed_preparation.validity import SeedValidityError, validate_prepared


class Command(BaseCommand):
    help = "Seed 작업과 운영 검토 대기 상태를 JSON으로 확인합니다."

    def handle(self, *args, **options):
        now = timezone.now()
        seed_jobs = CreativeJob.objects.filter(run__project__seed_preparation__isnull=False)
        oldest = seed_jobs.filter(status__in=["queued", "retry"]).order_by("created_at").first()
        oldest_seconds = int((now - oldest.created_at).total_seconds()) if oldest else None
        last = seed_jobs.filter(heartbeat_at__isnull=False).order_by("-heartbeat_at").first()
        errors = {
            item["error_code"] or "UNKNOWN": item["count"]
            for item in CreativeRun.objects.filter(
                project__seed_preparation__isnull=False,
                status__in=[CreativeRun.Status.FAILED, CreativeRun.Status.PARTIAL],
            ).values("error_code").annotate(count=Count("id"))
        }
        waiting = {}
        for kind in SeedReview.Kind.values:
            first = SeedReview.objects.filter(kind=kind, status="pending").order_by("requested_at").first()
            waiting[kind] = int((now - first.requested_at).total_seconds()) if first else None
        prepared = SeedPreparation.objects.filter(status="prepared")
        valid_prepared = 0
        for preparation in prepared:
            try:
                validate_prepared(preparation, verify_files=False)
            except SeedValidityError:
                continue
            valid_prepared += 1
        payload = {
            "checked_at": now.isoformat(),
            "worker_last_heartbeat_at": last.heartbeat_at.isoformat() if last else None,
            "oldest_pending_job_seconds": oldest_seconds,
            "run_errors": errors,
            "review_wait_seconds": waiting,
            "prepared_count": prepared.count(),
            "valid_prepared_count": valid_prepared,
        }
        self.stdout.write(json.dumps(payload, ensure_ascii=False, sort_keys=True))
        if oldest_seconds is not None and oldest_seconds > int(timedelta(minutes=30).total_seconds()):
            raise SystemExit(1)
