from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from growth.models import Experiment, Visit
from meta_ads.models import ExperimentVisitDaily

KST = ZoneInfo("Asia/Seoul")


def rebuild_visit_daily(since, until, experiments=None):
    experiments = experiments or Experiment.objects.all()
    now = timezone.now()
    current = since
    while current <= until:
        start = datetime.combine(current, time.min, tzinfo=KST).astimezone(ZoneInfo("UTC"))
        end = start + timedelta(days=1)
        is_final = now >= end + timedelta(hours=24)
        for experiment in experiments:
            for source in (
                Visit.TrafficSource.META_LINK,
                Visit.TrafficSource.LEGACY_OR_OTHER,
            ):
                visits = Visit.objects.filter(
                    experiment=experiment,
                    traffic_source=source,
                    created_at__gte=start,
                    created_at__lt=end,
                )
                counts = visits.aggregate(
                    visits=Count("id", distinct=True),
                    questionnaires=Count(
                        "id", filter=Q(answered_at__isnull=False), distinct=True
                    ),
                    matches=Count(
                        "id",
                        filter=Q(recommendations__experiment=experiment),
                        distinct=True,
                    ),
                    outbound_visits=Count(
                        "id",
                        filter=Q(
                            recommendations__experiment=experiment,
                            recommendations__clicked_at__isnull=False,
                        ),
                        distinct=True,
                    ),
                )
                with transaction.atomic():
                    ExperimentVisitDaily.objects.update_or_create(
                        experiment=experiment,
                        date=current,
                        traffic_source=source,
                        defaults={**counts, "is_final": is_final, "computed_at": now},
                    )
        current += timedelta(days=1)
