import uuid

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import (
    AccountProfile,
    AdvertiserAccount,
    ConsentAcceptance,
    ConsentDocument,
)

from .models import Experiment, Product


@override_settings(
    ADVERTISER_KAKAO_ENABLED=True,
    LEGACY_RECEIPT_SUNSET_AT="2099-01-01T00:00:00Z",
)
class AdvertiserProductApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient(enforce_csrf_checks=True)
        self.user, self.advertiser = self.create_advertiser("owner", "소유자")

    def create_advertiser(self, username, display_name):
        user = get_user_model().objects.create_user(username)
        AccountProfile.objects.create(
            user=user,
            status=AccountProfile.Status.ACTIVE,
            display_name=display_name,
            signup_completed_at=timezone.now(),
        )
        account = AdvertiserAccount.objects.create(owner_user=user)
        for document in ConsentDocument.objects.all():
            ConsentAcceptance.objects.create(
                user=user,
                document=document,
                source=ConsentAcceptance.Source.SIGNUP,
            )
        return user, account

    def login(self, user=None):
        user = user or self.user
        self.client.force_login(user)
        profile = user.account_profile
        session = self.client.session
        session["auth_version"] = profile.auth_version
        session["authenticated_at"] = timezone.now().isoformat()
        session["last_seen_at"] = timezone.now().isoformat()
        session.save()
        response = self.client.get("/api/auth/csrf/")
        return response.data["csrf_token"]

    def submit(self, url, key, csrf_token):
        return self.client.post(
            "/api/submissions/",
            {"url": url},
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(key),
            HTTP_X_CSRFTOKEN=csrf_token,
            HTTP_ORIGIN="http://localhost:3100",
        )

    def test_submission_requires_active_account_and_csrf(self):
        unauthenticated = self.client.post(
            "/api/submissions/", {"url": "https://example.com"}, format="json"
        )
        self.assertEqual(unauthenticated.status_code, 403)
        token = self.login()
        missing_csrf = self.client.post(
            "/api/submissions/",
            {"url": "https://example.com"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(missing_csrf.status_code, 403)
        self.assertEqual(
            self.submit("https://example.com", uuid.uuid4(), token).status_code, 201
        )

    def test_submission_is_owned_and_idempotent(self):
        token = self.login()
        key = uuid.uuid4()
        first = self.submit("example.com/new#fragment", key, token)
        second = self.submit("example.com/new#fragment", key, token)
        conflict = self.submit("example.org/other", key, token)
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(first.data, second.data)
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(Product.objects.count(), 1)
        product = Product.objects.get()
        self.assertEqual(product.advertiser, self.advertiser)
        self.assertFalse(product.receipt_enabled)
        self.assertNotIn("receipt_token", first.data)

    def test_list_and_detail_are_scoped_to_owner(self):
        token = self.login()
        product_id = self.submit("https://example.com", uuid.uuid4(), token).data["id"]
        listing = self.client.get("/api/advertiser/products/")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.data["results"][0]["id"], product_id)

        other, _ = self.create_advertiser("other", "다른 사용자")
        self.client.logout()
        self.login(other)
        self.assertEqual(
            self.client.get(f"/api/advertiser/products/{product_id}/").status_code, 404
        )

    def test_only_unowned_legacy_receipt_is_available(self):
        legacy = Product.objects.create(url="https://legacy.example")
        owned = Product.objects.create(
            url="https://owned.example",
            advertiser=self.advertiser,
            receipt_enabled=False,
        )
        self.assertEqual(
            self.client.get(f"/api/submissions/{legacy.receipt_token}/").status_code, 200
        )
        self.assertEqual(
            self.client.get(f"/api/submissions/{owned.receipt_token}/").status_code, 404
        )

    def test_suspended_owner_product_is_not_recommended(self):
        product = Product.objects.create(
            url="https://example.com",
            name="제품",
            tagline="설명",
            category="생산성",
            target_roles=["founder"],
            needs=["productivity"],
            status=Product.Status.SELECTED,
            advertiser=self.advertiser,
            receipt_enabled=False,
        )
        Experiment.objects.create(
            product=product,
            name="실험",
            status=Experiment.Status.RUNNING,
            hypothesis="가설",
        )
        visit = self.client.post("/api/visits/", {"campaign": ""}, format="json").data["id"]
        before = self.client.post(
            "/api/matches/",
            {"visit": visit, "role": "founder", "need": "productivity"},
            format="json",
        )
        self.assertEqual(len(before.data["results"]), 1)
        self.user.account_profile.status = AccountProfile.Status.SUSPENDED
        self.user.account_profile.save(update_fields=["status", "updated_at"])
        new_visit = self.client.post("/api/visits/", {"campaign": ""}, format="json").data["id"]
        after = self.client.post(
            "/api/matches/",
            {"visit": new_visit, "role": "founder", "need": "productivity"},
            format="json",
        )
        self.assertEqual(after.data["results"], [])
