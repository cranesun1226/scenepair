from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from growth.models import Experiment, Visit
from meta_ads.models import ExperimentVisitDaily
from meta_ads.services.aggregates import KST, rebuild_visit_daily


class Command(BaseCommand):
    help = "Delete anonymous visits older than 90 days and their recommendations. Export metrics first."

    def add_arguments(self, parser):
        parser.add_argument(
            "--execute",
            action="store_true",
            help="Delete records; default is a count-only preview.",
        )

    def handle(self, *args, **options):
        records = Visit.objects.filter(created_at__lt=timezone.now() - timedelta(days=90))
        count = records.count()
        if options["execute"]:
            dated = records.filter(experiment__isnull=False)
            if dated.exists():
                since = dated.earliest("created_at").created_at.astimezone(KST).date()
                until = dated.latest("created_at").created_at.astimezone(KST).date()
                experiment_ids = dated.values_list("experiment_id", flat=True).distinct()
                rebuild_visit_daily(
                    since,
                    until,
                    experiments=Experiment.objects.filter(pk__in=experiment_ids),
                )
                incomplete = ExperimentVisitDaily.objects.filter(
                    experiment_id__in=experiment_ids,
                    date__range=(since, until),
                    is_final=False,
                ).exists()
                if incomplete:
                    self.stderr.write("Final 일별 집계를 만들지 못해 원본 방문을 삭제하지 않았습니다.")
                    return
            records.delete()
            self.stdout.write(f"Deleted {count} visits and associated recommendations.")
        else:
            self.stdout.write(
                f"{count} visits older than 90 days. Use --execute to delete. Export metrics first."
            )
