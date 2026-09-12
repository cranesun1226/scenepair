import json
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from statistics import median

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from creative_agent.models import CreativeRun
from seed_preparation.models import SeedEvent, SeedPreparation, SeedReview
from seed_preparation.validity import SeedValidityError, validate_prepared


def parse_boundary(value, *, end=False):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CommandError("날짜는 ISO 8601 형식이어야 합니다.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_timezone.utc)
    return parsed


def duration_summary(values):
    return {"median_seconds": median(values) if values else None, "sample_count": len(values)}


def ratio(numerator, denominator):
    return {"value": numerator / denominator if denominator else None, "numerator": numerator, "denominator": denominator}


class Command(BaseCommand):
    help = "Seed 준비 제품 검증 지표를 JSON으로 출력합니다."

    def add_arguments(self, parser):
        parser.add_argument("--from", dest="from_value")
        parser.add_argument("--to", dest="to_value")
        parser.add_argument("--exclude-advertiser", action="append", default=[])

    def handle(self, *args, **options):
        now = timezone.now()
        start = parse_boundary(options["from_value"]) or now - timedelta(days=30)
        end = parse_boundary(options["to_value"]) or now
        if start >= end:
            raise CommandError("from은 to보다 앞서야 합니다.")
        preparations = SeedPreparation.objects.filter(created_at__gte=start, created_at__lt=end)
        if options["exclude_advertiser"]:
            preparations = preparations.exclude(advertiser_id__in=options["exclude_advertiser"])
        ids = list(preparations.values_list("id", flat=True))
        approval_times = []
        for preparation in preparations:
            event = preparation.events.filter(event_type="approval_submitted").order_by("occurred_at").first()
            if event:
                approval_times.append((event.occurred_at - preparation.created_at).total_seconds())
        review_waits = {}
        for kind in SeedReview.Kind.values:
            review_waits[kind] = duration_summary([
                (item.decided_at - item.requested_at).total_seconds()
                for item in SeedReview.objects.filter(
                    preparation_id__in=ids, kind=kind, decided_at__isnull=False
                )
            ])
        analyze_runs = CreativeRun.objects.filter(
            project__seed_preparation__id__in=ids,
            kind=CreativeRun.Kind.ANALYZE_ONLY,
        ).exclude(status=CreativeRun.Status.CANCELLED)
        generation_runs = CreativeRun.objects.filter(
            project__seed_preparation__id__in=ids,
            kind__in=["generate_from_review", "copy", "image", "concept"],
        ).exclude(status=CreativeRun.Status.CANCELLED)
        prepared_ids = SeedEvent.objects.filter(
            preparation_id__in=ids, event_type="prepared"
        ).values("preparation_id").distinct().count()
        supply_by_cohort = {}
        for preparation in SeedPreparation.objects.filter(status="prepared"):
            try:
                current, verified = validate_prepared(preparation, verify_files=False)
            except SeedValidityError:
                continue
            snapshot = current.current_product_review.cohort_snapshot
            key = (str(current.current_product_review.cohort_id), snapshot["version"], snapshot["name"])
            item = supply_by_cohort.setdefault(key, {
                "current_product_review__cohort_id": key[0],
                "current_product_review__cohort_snapshot__version": key[1],
                "current_product_review__cohort_snapshot__name": key[2],
                "product_count": 0,
                "creative_count": 0,
            })
            item["product_count"] += 1
            item["creative_count"] += len(verified)
        supply = list(supply_by_cohort.values())
        payload = {
            "period": {"from": start.isoformat(), "to": end.isoformat()},
            "first_approval_time": duration_summary(approval_times),
            "review_wait_time": review_waits,
            "analysis_insufficient_rate": ratio(analyze_runs.filter(error_code="CONTENT_INSUFFICIENT").count(), analyze_runs.count()),
            "creative_generation_success_rate": ratio(generation_runs.filter(status__in=["ready", "partial"]).count(), generation_runs.count()),
            "preparation_completion_rate": ratio(prepared_ids, len(ids)),
            "current_supply_by_cohort": supply,
        }
        self.stdout.write(json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str))
