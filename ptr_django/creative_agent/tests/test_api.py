import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import (
    AccountProfile,
    AdvertiserAccount,
    ConsentAcceptance,
    ConsentDocument,
)
from creative_agent.models import CreativeProject, CreativeRun
from growth.models import Product


@override_settings(AI_CREATIVE_ENABLED=True, LEGACY_AD_WORKFLOW_WRITES_ENABLED=True)
class CreativeApiTests(TestCase):
    def setUp(self):
        self.client = APIClient(enforce_csrf_checks=True)
        self.user, self.advertiser = self.create_advertiser("creative-api-owner")
        self.csrf = self.login(self.user)

    def create_advertiser(self, username):
        user = get_user_model().objects.create_user(username)
        AccountProfile.objects.create(
            user=user,
            status=AccountProfile.Status.ACTIVE,
            display_name=username,
            signup_completed_at=timezone.now(),
        )
        advertiser = AdvertiserAccount.objects.create(owner_user=user)
        for document in ConsentDocument.objects.all():
            ConsentAcceptance.objects.create(
                user=user,
                document=document,
                source=ConsentAcceptance.Source.SIGNUP,
            )
        return user, advertiser

    def login(self, user):
        self.client.force_login(user)
        session = self.client.session
        session["auth_version"] = user.account_profile.auth_version
        session["authenticated_at"] = timezone.now().isoformat()
        session["last_seen_at"] = timezone.now().isoformat()
        session.save()
        return self.client.get("/api/auth/csrf/").data["csrf_token"]

    def post(self, path, data, *, key=None):
        return self.client.post(
            path,
            data,
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(key or uuid.uuid4()),
            HTTP_X_CSRFTOKEN=self.csrf,
            HTTP_ORIGIN="http://localhost:3100",
        )

    def test_url_creation_is_atomic_and_idempotent(self):
        key = uuid.uuid4()
        payload = {
            "url": "example.com/product#details",
            "start": True,
            "rights_attested": True,
            "rights_notice_version": "creative-assets-2026-09.v1",
        }
        first = self.post("/api/advertiser/creative-projects/", payload, key=key)
        second = self.post("/api/advertiser/creative-projects/", payload, key=key)

        self.assertEqual(first.status_code, 202, first.data)
        self.assertEqual(first.data, second.data)
        self.assertEqual(Product.objects.count(), 1)
        self.assertEqual(CreativeProject.objects.count(), 1)
        self.assertEqual(CreativeRun.objects.count(), 1)
        self.assertEqual(first.data["project"]["source_url"], "https://example.com/product")

    @override_settings(LEGACY_AD_WORKFLOW_WRITES_ENABLED=False)
    def test_legacy_project_creation_is_blocked(self):
        response = self.post(
            "/api/advertiser/creative-projects/",
            {"manual_input": {"product_name": "우회 생성"}, "start": False},
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["error"]["code"], "USE_SEED_WORKFLOW")
        self.assertEqual(CreativeProject.objects.count(), 0)

    def test_manual_creation_does_not_create_fake_product(self):
        response = self.post(
            "/api/advertiser/creative-projects/",
            {
                "manual_input": {
                    "product_name": "수동 제품",
                    "description": "일정을 간단히 관리하는 서비스",
                    "benefits": ["한 화면에서 일정을 확인"],
                },
                "start": False,
            },
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIsNone(response.data["project"]["product_id"])
        self.assertEqual(Product.objects.count(), 0)

    def test_project_detail_hides_another_advertisers_project(self):
        project_id = self.post(
            "/api/advertiser/creative-projects/",
            {"manual_input": {"product_name": "비공개 제품"}, "start": False},
        ).data["project"]["id"]
        other, _ = self.create_advertiser("creative-api-other")
        self.client.logout()
        self.login(other)
        response = self.client.get(f"/api/advertiser/creative-projects/{project_id}/")
        self.assertEqual(response.status_code, 404)

    def test_input_change_requires_version_and_cancels_active_run(self):
        created = self.post(
            "/api/advertiser/creative-projects/",
            {"url": "https://example.com", "start": True},
        )
        project = created.data["project"]
        path = f"/api/advertiser/creative-projects/{project['id']}/"
        missing = self.client.patch(
            path,
            {"manual_input": {"product_name": "수정"}},
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
            HTTP_X_CSRFTOKEN=self.csrf,
            HTTP_ORIGIN="http://localhost:3100",
        )
        self.assertEqual(missing.status_code, 428)
        changed = self.client.patch(
            path,
            {"manual_input": {"product_name": "수정"}},
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
            HTTP_IF_MATCH=f'"{project["lock_version"]}"',
            HTTP_X_CSRFTOKEN=self.csrf,
            HTTP_ORIGIN="http://localhost:3100",
        )
        self.assertEqual(changed.status_code, 200, changed.data)
        self.assertEqual(changed.data["input_version"], 2)
        self.assertEqual(CreativeRun.objects.get().status, CreativeRun.Status.CANCELLED)
