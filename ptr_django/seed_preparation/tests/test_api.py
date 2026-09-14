import uuid

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from growth.models import Product
from seed_preparation.models import SeedPreparation

from .base import SeedApiMixin


@override_settings(AI_CREATIVE_ENABLED=True)
class SeedPreparationApiTests(SeedApiMixin, TestCase):
    def setUp(self):
        self.client = APIClient(enforce_csrf_checks=True)
        self.user, self.advertiser = self.create_advertiser("seed-owner")
        self.csrf = self.login(self.user)

    def create(self, payload=None, key=None):
        return self.mutate(
            "post", "/api/advertiser/seed-preparations/", payload or self.seed_payload(), key=key
        )

    def test_create_is_atomic_idempotent_and_private(self):
        key = uuid.uuid4()
        first = self.create(key=key)
        second = self.create(key=key)
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(first.data, second.data)
        self.assertEqual(SeedPreparation.objects.count(), 1)
        preparation = SeedPreparation.objects.get()
        self.assertFalse(preparation.product.receipt_enabled)
        self.assertEqual(preparation.project.runs.count(), 0)
        self.assertIn("ETag", first)

        other, _ = self.create_advertiser("seed-other")
        self.client.logout()
        self.csrf = self.login(other)
        hidden = self.client.get(f"/api/advertiser/seed-preparations/{preparation.id}/")
        self.assertEqual(hidden.status_code, 404)

    def test_account_flag_does_not_split_the_unified_workspace(self):
        created = self.create()
        preparation = SeedPreparation.objects.get()
        self.advertiser.seed_preparation_enabled = False
        self.advertiser.save(update_fields=["seed_preparation_enabled"])
        detail = self.client.get(f"/api/advertiser/seed-preparations/{preparation.id}/")
        self.assertEqual(detail.status_code, 200)
        update = self.mutate(
            "patch",
            f"/api/advertiser/seed-preparations/{preparation.id}/",
            {
                "manual_input": {"product_name": "수정"},
                "rights_attested": True,
                "rights_notice_version": "creative-assets-2026-09.v1",
            },
            version=created.data["preparation"]["lock_version"],
        )
        self.assertEqual(update.status_code, 200)
        archived = self.mutate(
            "post",
            f"/api/advertiser/seed-preparations/{preparation.id}/archive/",
            {"confirm": True},
            version=update.data["preparation"]["lock_version"],
        )
        self.assertEqual(archived.status_code, 200, archived.data)

    def test_update_requires_if_match_and_noop_keeps_version(self):
        created = self.create()
        preparation = created.data["preparation"]
        path = f"/api/advertiser/seed-preparations/{preparation['id']}/"
        missing = self.mutate("patch", path, {"manual_input": {"product_name": "변경"}})
        self.assertEqual(missing.status_code, 428)
        noop = self.mutate(
            "patch", path,
            {"manual_input": {"product_name": "Seed 제품 one"}},
            version=preparation["lock_version"],
        )
        self.assertEqual(noop.status_code, 200, noop.data)
        self.assertEqual(noop.data["preparation"]["input_version"], 1)
        changed = self.mutate(
            "patch", path,
            {"manual_input": {"product_name": "변경"}, "rights_attested": True,
             "rights_notice_version": "creative-assets-2026-09.v1"},
            version=noop.data["preparation"]["lock_version"],
        )
        self.assertEqual(changed.status_code, 200, changed.data)
        self.assertEqual(changed.data["preparation"]["input_version"], 2)

    def test_existing_product_is_copied_and_old_api_is_blocked(self):
        source = Product.objects.create(
            advertiser=self.advertiser,
            url="https://example.org/original",
            name="공개 원본",
            description="원본 설명",
            status=Product.Status.SELECTED,
        )
        payload = self.seed_payload("copied") | {"product_id": str(source.id)}
        created = self.create(payload)
        self.assertEqual(created.status_code, 201, created.data)
        preparation = SeedPreparation.objects.get()
        self.assertNotEqual(preparation.product_id, source.id)
        source.refresh_from_db()
        self.assertEqual(source.status, Product.Status.SELECTED)
        legacy = self.client.get(f"/api/advertiser/products/{preparation.product_id}/")
        self.assertEqual(legacy.status_code, 409)
        project = self.client.get(f"/api/advertiser/creative-projects/{preparation.project_id}/")
        self.assertEqual(project.status_code, 409)

    def test_limit_is_enforced_server_side(self):
        for index in range(5):
            response = self.create(self.seed_payload(str(index)))
            self.assertEqual(response.status_code, 201, response.data)
        filtered = self.client.get(
            "/api/advertiser/seed-preparations/", {"status": SeedPreparation.Status.CREATIVE_EDITING}
        )
        self.assertEqual(filtered.status_code, 200, filtered.data)
        self.assertEqual(filtered.data["items"], [])
        self.assertEqual(filtered.data["active_count"], 5)
        limited = self.create(self.seed_payload("six"))
        self.assertEqual(limited.status_code, 409)
        self.assertEqual(limited.data["error"]["code"], "LIMIT_REACHED")

    def test_seed_url_and_unknown_fields_are_rejected(self):
        http = self.create(self.seed_payload() | {"url": "http://example.com/product"})
        self.assertEqual(http.status_code, 400)
        custom_port = self.create(self.seed_payload() | {"url": "https://example.com:444/product"})
        self.assertEqual(custom_port.status_code, 400)
        literal = self.create(self.seed_payload() | {"url": "https://8.8.8.8/product"})
        self.assertEqual(literal.status_code, 400)
        unknown = self.create(self.seed_payload() | {"amount": 30_000})
        self.assertEqual(unknown.status_code, 400)
        self.assertIn("amount", unknown.data["error"]["fields"])

    def test_changed_input_requires_current_rights_attestation(self):
        created = self.create()
        preparation = created.data["preparation"]
        response = self.mutate(
            "patch",
            f"/api/advertiser/seed-preparations/{preparation['id']}/",
            {"manual_input": {"product_name": "권리 확인 없는 변경"}},
            version=preparation["lock_version"],
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["error"]["code"], "RIGHTS_REQUIRED")

    def test_lifecycle_actions_filters_and_stale_version(self):
        created = self.create().data["preparation"]
        path = f"/api/advertiser/seed-preparations/{created['id']}"
        archived = self.mutate("post", f"{path}/archive/", {"confirm": True}, version=created["lock_version"])
        self.assertEqual(archived.status_code, 200, archived.data)
        self.assertIsNone(archived.data["preparation"]["purge_after"])
        listing = self.client.get("/api/advertiser/work-items/").data
        self.assertEqual(listing["items"], [])
        self.assertEqual(listing["active_count"], 0)
        self.assertEqual(listing["counts"]["archived"], 1)
        stale = self.mutate("post", f"{path}/restore/", {"confirm": True}, version=created["lock_version"])
        self.assertEqual(stale.status_code, 409)
        trashed = self.mutate("post", f"{path}/trash/", {"confirm": True}, version=archived.data["preparation"]["lock_version"])
        self.assertEqual(trashed.status_code, 200, trashed.data)
        self.assertIsNotNone(trashed.data["preparation"]["purge_after"])
        item = self.client.get("/api/advertiser/work-items/?filter=trashed").data["items"][0]
        self.assertEqual(item["allowed_actions"], ["restore"])
        self.assertEqual(item["lock_version"], trashed.data["preparation"]["lock_version"])
        restored = self.mutate("post", f"{path}/restore/", {"confirm": True}, version=item["lock_version"])
        self.assertEqual(restored.status_code, 200, restored.data)
        self.assertEqual(restored.data["preparation"]["status"], "draft")
        self.assertIsNone(restored.data["preparation"]["purge_after"])

    def test_trash_requires_owner_confirmation_and_idempotency(self):
        created = self.create().data["preparation"]
        path = f"/api/advertiser/seed-preparations/{created['id']}/trash/"
        denied = self.mutate("post", path, {"confirm": False}, version=created["lock_version"])
        self.assertEqual(denied.status_code, 400)
        key = uuid.uuid4()
        first = self.mutate("post", path, {"confirm": True}, version=created["lock_version"], key=key)
        retry = self.mutate("post", path, {"confirm": True}, version=created["lock_version"], key=key)
        self.assertEqual(first.data, retry.data)
        other, _ = self.create_advertiser("lifecycle-other")
        self.csrf = self.login(other)
        denied = self.mutate("post", path, {"confirm": True}, version=first.data["preparation"]["lock_version"])
        self.assertEqual(denied.status_code, 404)
