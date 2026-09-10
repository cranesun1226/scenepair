from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from accounts.models import AdvertiserAccount
from growth.models import Experiment, Product, Visit
from meta_ads.models import (
    ExperimentMetaBinding,
    ExperimentVisitDaily,
    MetaAdAccount,
    MetaCampaign,
    MetaCampaignDaily,
    MetaConnection,
    MetaSyncCoverage,
)
from meta_ads.services.reports import build_report


class MetaAdsReportTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("report-owner")
        advertiser = AdvertiserAccount.objects.create(owner_user=user)
        product = Product.objects.create(
            advertiser=advertiser,
            receipt_enabled=False,
            url="https://example.com",
            name="러닝메이트",
            status=Product.Status.SELECTED,
        )
        self.experiment = Experiment.objects.create(
            product=product,
            name="신규 고객 탐색",
            hypothesis="가설",
            target_cost_per_outbound=Decimal("2000"),
        )
        connection = MetaConnection.objects.create(
            advertiser=advertiser,
            status=MetaConnection.Status.CONNECTED,
        )
        account = MetaAdAccount.objects.create(
            connection=connection,
            external_id="1111",
            name="계정",
            currency="KRW",
            timezone_name="Asia/Seoul",
            account_status="1",
            last_success_at=timezone.now(),
        )
        campaign = MetaCampaign.objects.create(
            ad_account=account,
            external_id="2222",
            name="캠페인",
            last_seen_at=timezone.now(),
        )
        self.until = timezone.localdate() - timedelta(days=3)
        self.since = self.until - timedelta(days=6)
        self.binding = ExperimentMetaBinding.objects.create(
            experiment=self.experiment,
            campaign=campaign,
            measurement_status=ExperimentMetaBinding.MeasurementStatus.VERIFIED,
            comparable_from=self.since,
        )
        spend_by_day = [8000, 9000, 10000, 12000, 11000, 14000, 6000]
        impressions_by_day = [1000, 1200, 1300, 1500, 1600, 1800, 1600]
        clicks_by_day = [20, 25, 25, 30, 30, 35, 35]
        internal = [
            (22, 18, 14, 5),
            (21, 17, 13, 4),
            (22, 18, 14, 4),
            (21, 17, 13, 4),
            (22, 18, 14, 5),
            (21, 17, 13, 4),
            (21, 15, 9, 4),
        ]
        for offset in range(7):
            day = self.since + timedelta(days=offset)
            MetaCampaignDaily.objects.create(
                campaign=campaign,
                date=day,
                spend=Decimal(spend_by_day[offset]),
                impressions=impressions_by_day[offset],
                link_clicks=clicks_by_day[offset],
                field_availability={"inline_link_clicks": True},
                fetched_at=timezone.now(),
            )
            MetaSyncCoverage.objects.create(
                campaign=campaign,
                date=day,
                fetched_at=timezone.now(),
            )
            values = internal[offset]
            ExperimentVisitDaily.objects.create(
                experiment=self.experiment,
                date=day,
                traffic_source=Visit.TrafficSource.META_LINK,
                visits=values[0],
                questionnaires=values[1],
                matches=values[2],
                outbound_visits=values[3],
                is_final=True,
                computed_at=timezone.now(),
            )

    def test_fixed_fixture_uses_weighted_totals_and_decimal_math(self):
        report = build_report(self.experiment, self.since, self.until, include_comparison=False)
        metrics = report["metrics"]
        self.assertEqual(report["measurement_since"], self.since.isoformat())
        self.assertEqual(metrics["meta_spend"]["value"], "70000.00")
        self.assertEqual(metrics["meta_impressions"]["value"], 10000)
        self.assertEqual(metrics["meta_link_clicks"]["value"], 200)
        self.assertEqual(metrics["meta_link_ctr"]["value"], "2.0000")
        self.assertEqual(metrics["meta_link_cpc"]["value"], "350.0000")
        self.assertEqual(metrics["tracked_visits"]["value"], 150)
        self.assertEqual(metrics["questionnaire_rate"]["value"], "80.0000")
        self.assertEqual(metrics["match_rate"]["value"], "75.0000")
        self.assertEqual(metrics["outbound_rate"]["value"], "33.3333")
        self.assertEqual(metrics["outbound_visits"]["value"], 30)
        self.assertEqual(metrics["cost_per_outbound"]["value"], "2333.3333")

    def test_zero_outbound_returns_reason_instead_of_zero_cost(self):
        ExperimentVisitDaily.objects.update(outbound_visits=0)
        report = build_report(self.experiment, self.since, self.until, include_comparison=False)
        result = report["metrics"]["cost_per_outbound"]
        self.assertIsNone(result["value"])
        self.assertEqual(result["reason"], "zero_denominator")

    def test_missing_day_hides_period_total_without_overwriting_series(self):
        MetaSyncCoverage.objects.filter(date=self.until).delete()
        report = build_report(self.experiment, self.since, self.until, include_comparison=False)
        self.assertEqual(report["metrics"]["meta_spend"]["availability"], "unavailable")
        self.assertIn(self.until.isoformat(), report["coverage"]["missing_dates"])
        self.assertEqual(len(report["series"]), 7)

    def test_provisional_day_is_excluded_from_insight_evidence(self):
        self.experiment.target_cost_per_outbound = Decimal("1000")
        self.experiment.save(update_fields=["target_cost_per_outbound"])
        ExperimentVisitDaily.objects.filter(date=self.until).update(is_final=False)

        report = build_report(self.experiment, self.since, self.until, include_comparison=False)

        self.assertEqual(report["insights"][0]["rule_id"], "goal_exceeded")
        self.assertEqual(
            report["insights"][0]["evidence"]["until"],
            (self.until - timedelta(days=1)).isoformat(),
        )

    def test_provisional_day_hides_period_comparison(self):
        ExperimentVisitDaily.objects.filter(date=self.until).update(is_final=False)

        report = build_report(self.experiment, self.since, self.until)

        self.assertFalse(report["comparison"]["available"])
        self.assertEqual(report["comparison"]["reason"], "provisional_data")

    def test_report_exposes_measurement_start_for_partial_period_context(self):
        requested_since = self.since - timedelta(days=7)

        report = build_report(
            self.experiment,
            requested_since,
            self.until,
            include_comparison=False,
        )

        self.assertEqual(report["measurement_since"], self.since.isoformat())
        self.assertEqual(report["metrics"]["outbound_visits"]["value"], 30)
