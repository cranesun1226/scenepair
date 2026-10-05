"""탐색 분석 동의, 전체 후보 정렬, 추정치의 경계를 검증한다."""

import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from compliance.test_factories import member
from creators.models import CreatorProfile, MetricSnapshot

from .audience import CONSENT_VERSION, replace_audience_slices, target_cpv
from .models import ChannelAudienceSlice, CollaborationPrice, CollaborationProfile, MatchOffer
from .test_factories import advertiser_for
from .tests_discovery import make_business, make_channel


@override_settings(ADVERTISER_AUDIENCE_ENABLED=True, MATCHING_EMAIL_ENABLED=False)
class AudienceDiscoveryTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        advertiser = user_model.objects.create_user(username="audience-advertiser")
        creator = user_model.objects.create_user(username="audience-creator")
        member(creator)
        self.account = make_business(advertiser, "시청자 테스트 광고주")
        CreatorProfile.objects.create(user=creator, consented_at=timezone.now())
        self.channel = make_channel(
            creator, "audience-channel", "시청자 테스트 채널", prices={"PLANNED": 100000}
        )
        from compliance.test_factories import share

        share(self.channel, self.account)
        self.channel.avg_views = 10000
        self.channel.avg_views_at = timezone.now()
        self.channel.save(update_fields=["avg_views", "avg_views_at"])
        self.business = Client(HTTP_HOST="localhost:3200")
        self.business.force_login(advertiser)
        self.business.cookies["porturun_business_session"] = self.business.cookies[
            "porturun_influencer_session"
        ].value
        self.creator = Client(HTTP_HOST="localhost:3100")
        self.creator.force_login(creator)
        self.payload = {
            "status": "AVAILABLE",
            "rows": [
                {"ageGroup": "age25-34", "gender": "female", "viewerPercentage": 20},
                {"ageGroup": "age25-34", "gender": "male", "viewerPercentage": 10},
                {"ageGroup": "age35-44", "gender": "female", "viewerPercentage": 15},
            ],
        }
        MetricSnapshot.objects.create(
            channel=self.channel,
            report="demographics",
            period=90,
            payload=self.payload,
            collected_at=timezone.now(),
        )
        replace_audience_slices(self.channel.pk, self.payload, timezone.now())

    def listing(self, **params):
        return self.business.get(
            "/api/business/creator-channels/", {"age": "age25-34", "gender": "female", **params}
        )

    def test_existing_consent_does_not_expose_audience_until_new_opt_in(self):
        before = self.listing().json()["creators"][0]
        self.assertIsNone(before["target_share"])
        self.assertIsNone(before["target_cpv"])
        profile = CollaborationProfile.objects.get(channel=self.channel)
        profile.analytics_consent_version = CONSENT_VERSION
        profile.analytics_consented_at = timezone.now()
        profile.save()
        after = self.listing().json()["creators"][0]
        self.assertEqual(after["target_share"], 20)
        self.assertEqual(after["target_cpv"], 50)
        self.assertEqual(target_cpv(100000, 10000, 20), 50)

    def test_ppl_rows_use_their_own_price_and_share_consent(self):
        profile = CollaborationProfile.objects.get(channel=self.channel)
        CollaborationPrice.objects.create(profile=profile, ppl_type="SHORTS", amount=50000)
        path = "/api/business/creators/?age=age25-34&gender=female&ordering=target_cpv_asc"
        rows = self.business.get(path).json()["creators"]
        self.assertTrue(all(row["target_share"] is None for row in rows))
        profile.analytics_consent_version = CONSENT_VERSION
        profile.analytics_consented_at = timezone.now()
        profile.save()
        response = self.business.get(path)
        self.assertEqual(response.status_code, 200, response.content)
        rows = response.json()["creators"]
        self.assertEqual([row["ppl_type"] for row in rows], ["SHORTS", "PLANNED"])
        self.assertEqual([row["target_cpv"] for row in rows], [25, 50])
        self.assertEqual([row["target_share"] for row in rows], [20, 20])

    def test_explicit_opt_in_indexes_existing_fresh_report(self):
        ChannelAudienceSlice.objects.filter(channel=self.channel).delete()
        response = self.creator.post(
            f"/api/matching/channels/{self.channel.pk}/profile/save/",
            data=json.dumps({"prices": {"PLANNED": 100000}, "analytics_consent": True}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ChannelAudienceSlice.objects.filter(channel=self.channel).count(), 3)
        self.assertEqual(self.listing().json()["creators"][0]["target_share"], 20)

    def test_data_deletion_removes_derived_audience_and_consent(self):
        response = self.creator.post(
            f"/api/channels/{self.channel.pk}/data/delete/", "{}", content_type="application/json"
        )
        self.assertEqual(response.status_code, 410)
        self.assertTrue(ChannelAudienceSlice.objects.filter(channel=self.channel).exists())

    def test_invalid_opt_in_type_is_rejected(self):
        response = self.creator.post(
            f"/api/matching/channels/{self.channel.pk}/profile/save/",
            data=json.dumps({"prices": {"PLANNED": 100000}, "analytics_consent": "true"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            CollaborationProfile.objects.get(channel=self.channel).analytics_consent_version, ""
        )

    def test_revocation_and_stale_or_failed_reports_hide_values(self):
        profile = CollaborationProfile.objects.get(channel=self.channel)
        profile.analytics_consent_version = CONSENT_VERSION
        profile.analytics_consented_at = timezone.now()
        profile.save()
        self.assertEqual(self.listing().json()["creators"][0]["target_share"], 20)
        ChannelAudienceSlice.objects.filter(channel=self.channel).update(
            collected_at=timezone.now() - timedelta(days=31)
        )
        self.assertIsNone(self.listing().json()["creators"][0]["target_cpv"])
        replace_audience_slices(
            self.channel.pk, {"status": "EMPTY_OR_LIMITED", "rows": []}, timezone.now()
        )
        self.assertFalse(ChannelAudienceSlice.objects.filter(channel=self.channel).exists())
        response = self.creator.post(
            f"/api/matching/channels/{self.channel.pk}/profile/analytics-consent/revoke/",
            data=json.dumps({}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(ChannelAudienceSlice.objects.filter(channel=self.channel).exists())
        self.assertIsNone(self.listing().json()["creators"][0]["target_share"])

    def test_stale_average_views_hides_target_cpv_but_preserves_share(self):
        CollaborationProfile.objects.filter(channel=self.channel).update(
            analytics_consent_version=CONSENT_VERSION, analytics_consented_at=timezone.now()
        )
        self.channel.avg_views_at = timezone.now() - timedelta(days=31)
        self.channel.save(update_fields=["avg_views_at"])
        row = self.listing().json()["creators"][0]
        self.assertEqual(row["target_share"], 20)
        self.assertIsNone(row["target_cpv"])
        detail = self.business.get(
            f"/api/business/creators/{self.channel.pk}/", {"age": "age25-34", "gender": "female"}
        ).json()["creator"]
        self.assertIsNone(detail["prices"][0]["target_cpv"])

    def test_target_sort_uses_whole_candidate_set_before_paging(self):
        profile = CollaborationProfile.objects.get(channel=self.channel)
        profile.analytics_consent_version = CONSENT_VERSION
        profile.analytics_consented_at = timezone.now()
        profile.save()
        for index, share in enumerate((5, 50), start=1):
            user = get_user_model().objects.create_user(username=f"audience-creator-{index}")
            channel = make_channel(
                user, f"audience-channel-{index}", f"다른 채널 {index}", prices={"PLANNED": 100000}
            )
            from compliance.test_factories import share as grant_share

            grant_share(channel, self.account)
            channel.avg_views = 10000
            channel.avg_views_at = timezone.now()
            channel.save(update_fields=["avg_views", "avg_views_at"])
            CollaborationProfile.objects.filter(channel=channel).update(
                analytics_consent_version=CONSENT_VERSION, analytics_consented_at=timezone.now()
            )
            replace_audience_slices(
                channel.pk,
                {
                    "status": "AVAILABLE",
                    "rows": [
                        {"ageGroup": "age25-34", "gender": "female", "viewerPercentage": share}
                    ],
                },
                timezone.now(),
            )
        result = self.listing(ordering="target_cpv_asc", limit=1).json()
        self.assertEqual(result["total"], 3)
        self.assertEqual(result["creators"][0]["target_share"], 50)

    def test_invalid_target_is_rejected(self):
        response = self.business.get("/api/business/creator-channels/", {"age": "age13-17"})
        self.assertEqual(response.status_code, 400)

    @override_settings(ADVERTISER_AUDIENCE_ENABLED=False)
    def test_release_gate_keeps_existing_discovery_without_new_analytics(self):
        CollaborationProfile.objects.filter(channel=self.channel).update(
            analytics_consent_version=CONSENT_VERSION, analytics_consented_at=timezone.now()
        )
        result = self.listing().json()
        self.assertFalse(result["analytics_enabled"])
        self.assertEqual(result["total"], 1)
        self.assertIsNone(result["creators"][0]["target_share"])
        detail = self.business.get(f"/api/business/creators/{self.channel.pk}/").json()["creator"]
        self.assertEqual(detail["reports"], {})

    @override_settings(ADVERTISER_AUDIENCE_ENABLED=False)
    def test_release_gate_rejects_unseen_consent_from_api(self):
        response = self.creator.post(
            f"/api/matching/channels/{self.channel.pk}/profile/save/",
            data=json.dumps({"prices": {"PLANNED": 100000}, "analytics_consent": True}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        profile = CollaborationProfile.objects.get(channel=self.channel)
        self.assertEqual(profile.analytics_consent_version, "")

    def test_pending_advertiser_cannot_access_analytics(self):
        user = get_user_model().objects.create_user(username="audience-pending")
        make_business(user, "미승인 광고주", status="WAITLIST")
        pending = Client(HTTP_HOST="localhost:3200")
        pending.force_login(user)
        pending.cookies["porturun_business_session"] = pending.cookies[
            "porturun_influencer_session"
        ].value
        self.assertEqual(pending.get("/api/business/creator-channels/").status_code, 403)
        self.assertEqual(pending.get(f"/api/business/creators/{self.channel.pk}/").status_code, 403)

    def test_offer_uses_same_opted_in_reports_and_revocation_hides_old_scope(self):
        CollaborationProfile.objects.filter(channel=self.channel).update(
            analytics_consent_version=CONSENT_VERSION, analytics_consented_at=timezone.now()
        )
        for period in (28, 90):
            MetricSnapshot.objects.create(
                channel=self.channel,
                report="summary",
                period=period,
                payload={"status": "AVAILABLE", "rows": [{"views": period * 100}]},
                collected_at=timezone.now(),
            )
        MetricSnapshot.objects.create(
            channel=self.channel,
            report="countries",
            period=90,
            payload={"status": "AVAILABLE", "rows": [{"country": "KR", "views": 1000}]},
            collected_at=timezone.now(),
        )
        advertiser = advertiser_for(self.account)
        offer = MatchOffer.objects.create(
            advertiser=advertiser,
            channel=self.channel,
            source="BUSINESS_SOURCED",
            status="SENT",
            expires_at=timezone.now() + timedelta(days=7),
            shared_fields=["summary"],
            share_consented_at=timezone.now(),
        )

        def reports():
            rows = self.business.get("/api/business/offers/").json()["offers"]
            return next(item["reports"] for item in rows if item["id"] == str(offer.pk))

        self.assertEqual(
            set(reports()), {"summary_28", "summary_90", "demographics_90", "countries_90"}
        )
        CollaborationProfile.objects.filter(channel=self.channel).update(
            analytics_consent_version="", analytics_consented_at=None
        )
        self.assertEqual(reports(), {})
