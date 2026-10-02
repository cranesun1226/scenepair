"""등록은 탈퇴 전까지 공개되며 폐기된 API는 상태를 변경할 수 없다."""

import json
from datetime import timedelta

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from accounts.services import unlink_cleanup, withdraw_user
from creators.models import Channel, CreatorProfile

from compliance.test_factories import member

from .models import Block, BusinessAccount, CollaborationPrice, CollaborationProfile
from .test_factories import advertiser_for


@override_settings(MATCHING_EMAIL_ENABLED=False)
class DirectoryPolicyTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.creator_user = User.objects.create_user(username="directory-policy-creator")
        member(self.creator_user)
        self.business_user = User.objects.create_user(username="directory-policy-business")
        CreatorProfile.objects.create(user=self.creator_user, consented_at=timezone.now())
        self.channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="directory-policy",
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        self.profile = CollaborationProfile.objects.create(
            channel=self.channel, consented_at=timezone.now(), onboarded_at=timezone.now()
        )
        CollaborationPrice.objects.create(profile=self.profile, ppl_type="SHORTS", amount=100000)
        self.business = BusinessAccount.objects.create(
            user=self.business_user,
            name="정책 광고주",
            status="REVIEW_APPROVED",
            consented_at=timezone.now(),
            started_at=timezone.now(),
        )
        advertiser_for(self.business)
        self.creator = Client(HTTP_HOST="localhost:3100")
        self.creator.force_login(self.creator_user)
        self.brand = Client(HTTP_HOST="localhost:3200")
        self.brand.force_login(self.business_user)
        self.brand.cookies["porturun_business_session"] = self.brand.cookies[
            "porturun_influencer_session"
        ].value

    def post(self, client, path, payload=None):
        return client.post(path, json.dumps(payload or {}), content_type="application/json")

    def test_registered_creator_is_listed_when_collection_stops(self):
        for status in ["PAUSED", "REAUTH_REQUIRED"]:
            Channel.objects.filter(pk=self.channel.pk).update(status=status)
            CollaborationProfile.objects.filter(pk=self.profile.pk).update(
                discovery_paused_at=timezone.now(), available=False
            )
            data = self.brand.get("/api/business/creators/").json()
            self.assertEqual(data["total"], 1)
            self.assertTrue(data["creators"][0]["listed"])
            self.assertFalse(data["creators"][0]["eligible"])

    def test_legacy_empty_conditions_remain_listed_and_ineligible(self):
        self.profile.prices.all().delete()
        self.profile.consented_at = None
        self.profile.save()
        data = self.brand.get("/api/business/creators/").json()
        self.assertEqual(data["total"], 1)
        self.assertIsNone(data["creators"][0]["price"])
        self.assertFalse(data["creators"][0]["eligible"])
        self.assertEqual(self.brand.get("/api/business/creator-channels/").json()["total"], 1)

    def test_external_unlink_cleans_collection_but_keeps_registration(self):
        unlink_cleanup(self.creator_user)
        self.channel.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(self.channel.status, "PAUSED")
        self.assertEqual(self.channel.metadata, {})
        self.assertIsNotNone(self.profile.onboarded_at)
        self.assertTrue(self.profile.prices.exists())
        self.assertEqual(self.brand.get("/api/business/creators/").json()["total"], 1)

    def test_first_business_approval_survives_review_and_withdrawal_removes_listing(self):
        registered = self.business.directory_registered_at
        self.business.status = "NEEDS_INFO"
        self.business.save()
        data = self.creator.get("/api/matching/companies/").json()
        self.assertEqual(data["total"], 1)
        self.assertFalse(data["advertisers"][0]["eligible"])
        self.business.refresh_from_db()
        self.assertEqual(self.business.directory_registered_at, registered)
        withdraw_user(self.business_user.pk)
        self.assertEqual(self.creator.get("/api/matching/companies/").json()["total"], 0)

    def test_creator_withdrawal_immediately_removes_listing(self):
        withdraw_user(self.creator_user.pk)
        self.assertEqual(self.brand.get("/api/business/creators/").json()["total"], 0)

    def test_removed_routes_are_authenticated_and_do_not_mutate(self):
        base = f"/api/matching/channels/{self.channel.pk}/profile/"
        paths = [
            base + "visibility/",
            base + "clear/",
            f"/api/channels/{self.channel.pk}/disconnect/",
            f"/api/channels/{self.channel.pk}/data/delete/",
            f"/api/channels/{self.channel.pk}/sync/",
            "/api/matching/blocks/",
            "/api/account/logout-everywhere/",
        ]
        for path in paths:
            with self.subTest(path=path):
                response = self.post(self.creator, path, {"visible": False})
                self.assertEqual(response.status_code, 410)
                self.assertEqual(response.json()["error"], "FEATURE_REMOVED")
                self.assertEqual(
                    self.post(Client(HTTP_HOST="localhost:3100"), path).status_code, 401
                )
        self.assertEqual(self.creator.get(base + "clear-impact/").status_code, 410)
        self.profile.refresh_from_db()
        self.assertTrue(self.profile.prices.exists())
        self.assertIsNone(self.profile.discovery_paused_at)
        self.assertNotIn(Block, admin.site._registry)
        self.assertFalse(Block.objects.exists())
