import uuid
from datetime import timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Experiment, Product, Recommendation, Visit


class GrowthFlowTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.product = Product.objects.create(
            url="https://example.com/tool?ref=keep&utm_source=old",
            name="Focus",
            tagline="작은 팀의 집중을 돕습니다.",
            category="생산성",
            target_roles=["founder", "team"],
            needs=["productivity"],
            status="selected",
        )
        self.experiment = Experiment.objects.create(
            product=self.product,
            name="제작자 집중",
            slug="focus-test",
            status="running",
            hypothesis="제품 이동당 비용 1000원 이하",
            spend=Decimal("2000"),
            report_as_of=timezone.localdate(),
        )

    def visit(self, campaign="focus-test"):
        response = self.client.post("/api/visits/", {"campaign": campaign}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["id"]

    def match(self, visit, role="founder", need="productivity"):
        return self.client.post(
            "/api/matches/", {"visit": visit, "role": role, "need": need}, format="json"
        )

    def test_submit_normalizes_url_and_private_receipt(self):
        response = self.client.post(
            "/api/submissions/", {"url": "example.com/new#fragment"}, format="json"
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["url"], "https://example.com/new")
        token = response.data["receipt_token"]
        product = Product.objects.get(receipt_token=token)
        self.assertNotEqual(str(product.pk), token)
        product.internal_notes = "secret internal decision"
        product.save()
        receipt = self.client.get(f"/api/submissions/{token}/")
        self.assertEqual(receipt.status_code, 200)
        self.assertNotIn("internal_notes", receipt.data)
        self.assertNotIn("receipt_token", receipt.data)
        self.assertIn("no-store", receipt["Cache-Control"])
        self.assertEqual(self.client.get(f"/api/submissions/{product.pk}/").status_code, 404)
        self.assertEqual(self.client.get("/api/submissions/").status_code, 405)

    def test_public_labels_and_match_reason_are_korean(self):
        options = self.client.get("/api/options/")
        self.assertEqual(options.status_code, 200)
        self.assertIn({"value": "communication", "label": "소통"}, options.data["needs"])
        self.assertEqual(self.product.get_status_display(), "선정")
        receipt = self.client.get(f"/api/submissions/{self.product.receipt_token}/")
        self.assertEqual(receipt.data["status_label"], "선정")
        result = self.match(self.visit()).data["results"][0]
        self.assertEqual(result["reason"], "1인 창업자 · 생산성에 맞는 제품이에요.")

    def test_invalid_url_uses_public_product_address_message(self):
        response = self.client.post(
            "/api/submissions/", {"url": "not-a-public-url"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.data["url"][0],
            "공개된 제품 주소를 확인해주세요. 예: https://example.com",
        )

    def test_duplicate_submission_does_not_leak_original_token(self):
        tokens = [
            self.client.post(
                "/api/submissions/", {"url": "https://example.com/"}, format="json"
            ).data["receipt_token"]
            for _ in range(2)
        ]
        self.assertNotEqual(*tokens)

    def test_reject_private_unsafe_and_malformed_urls(self):
        for url in [
            "http://127.0.0.1",
            "http://10.0.0.1",
            "http://localhost",
            "https://test.local",
            "file:///etc/passwd",
            "javascript:alert(1)",
            "https://user:pass@example.com",
            "https://example.com:99999",
            "https://example.com:8080",
            "https://[::1]",
        ]:
            with self.subTest(url=url):
                cache.clear()
                self.assertEqual(
                    self.client.post("/api/submissions/", {"url": url}, format="json").status_code,
                    400,
                )

    def test_complete_campaign_flow_and_idempotent_click(self):
        visit = self.visit()
        matched = self.match(visit)
        self.assertEqual(matched.status_code, 200)
        self.assertEqual(len(matched.data["results"]), 1)
        self.assertNotIn("url", matched.data["results"][0])
        go_url = matched.data["results"][0]["go_url"]
        for _ in range(2):
            outbound = self.client.get(go_url)
            self.assertEqual(outbound.status_code, 302)
        params = parse_qs(urlsplit(outbound["Location"]).query)
        self.assertEqual(params["utm_source"], ["porturun"])
        self.assertEqual(params["utm_campaign"], ["focus-test"])
        self.assertEqual(params["ref"], ["keep"])
        self.assertNotIn("role", params)
        m = self.experiment.metrics()
        self.assertEqual(
            (m["visits"], m["questionnaires"], m["matches"], m["clicks"]), (1, 1, 1, 1)
        )
        self.assertEqual(m["cost_per_click"], "2000")

    def test_match_retry_does_not_duplicate_recommendations(self):
        visit = self.visit()
        first, second = self.match(visit), self.match(visit)
        self.assertEqual(first.data, second.data)
        self.assertEqual(Recommendation.objects.count(), 1)
        self.assertEqual(self.match(visit, need="marketing").status_code, 409)

    def test_both_role_and_need_must_match(self):
        for role, need in [("personal", "productivity"), ("founder", "marketing")]:
            self.assertEqual(self.match(self.visit(), role, need).data["results"], [])

    def test_campaign_never_recommends_other_products(self):
        self.product.needs = ["marketing"]
        self.product.save()
        other = Product.objects.create(
            url="https://example.org",
            name="Other",
            tagline="Other",
            category="생산성",
            target_roles=["founder"],
            needs=["productivity"],
            status="selected",
        )
        Experiment.objects.create(
            product=other, name="Other", slug="other", status="running", hypothesis="test"
        )
        self.assertEqual(self.match(self.visit()).data["results"], [])

    def test_organic_outbound_excluded_from_paid_cpc(self):
        response = self.match(self.visit(campaign=""))
        self.client.get(response.data["results"][0]["go_url"])
        m = self.experiment.metrics()
        self.assertEqual(m["organic_clicks"], 1)
        self.assertEqual(m["clicks"], 0)
        self.assertIsNone(m["cost_per_click"])

    def test_paused_expired_future_unselected_are_not_public(self):
        for field, value in [
            ("status", "paused"),
            ("ends_at", timezone.now() - timedelta(seconds=1)),
            ("starts_at", timezone.now() + timedelta(days=1)),
        ]:
            with self.subTest(field=field):
                original = getattr(self.experiment, field)
                setattr(self.experiment, field, value)
                self.experiment.save()
                self.assertEqual(
                    self.client.post(
                        "/api/visits/", {"campaign": "focus-test"}, format="json"
                    ).status_code,
                    404,
                )
                self.assertEqual(self.match(self.visit(campaign="")).data["results"], [])
                setattr(self.experiment, field, original)
                self.experiment.save()
        self.product.status = "pending"
        self.product.save()
        self.assertEqual(self.match(self.visit(campaign="")).data["results"], [])

    def test_pause_after_matching_disables_redirect(self):
        result = self.match(self.visit()).data["results"][0]
        self.experiment.status = "paused"
        self.experiment.save()
        self.assertEqual(self.client.get(result["go_url"]).status_code, 404)
        self.assertIsNone(Recommendation.objects.get().clicked_at)

    def test_pause_between_visit_and_match(self):
        visit = self.visit()
        self.experiment.status = "paused"
        self.experiment.save()
        self.assertEqual(self.match(visit).status_code, 410)

    def test_unknown_and_stale_sessions_rejected(self):
        self.assertEqual(self.match(str(uuid.uuid4())).status_code, 404)
        visit = self.visit()
        Visit.objects.filter(pk=visit).update(created_at=timezone.now() - timedelta(days=2))
        self.assertEqual(self.match(visit).status_code, 404)

    def test_invalid_answers_rejected(self):
        self.assertEqual(self.match(self.visit(), role="admin").status_code, 400)

    def test_selection_requires_complete_profile(self):
        self.product.target_roles = []
        with self.assertRaises(ValidationError):
            self.product.full_clean()

    def test_experiment_validation(self):
        self.product.status = "pending"
        self.product.save()
        with self.assertRaises(ValidationError):
            self.experiment.full_clean()
        self.experiment.status = "draft"
        self.experiment.report_as_of = None
        with self.assertRaises(ValidationError):
            self.experiment.full_clean()

    def test_staff_auth_required(self):
        response = self.client.get("/admin/growth/product/")
        self.assertEqual(response.status_code, 302)
        user = get_user_model().objects.create_user("viewer", password="test-only-strong-password")
        self.client.force_login(user)
        self.assertEqual(self.client.get("/admin/growth/product/").status_code, 302)

    def test_admin_forms_load_and_save_profile(self):
        user = get_user_model().objects.create_superuser(
            "operator", password="test-only-strong-password"
        )
        self.client.force_login(user)
        response = self.client.get(f"/admin/growth/product/{self.product.pk}/change/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "target_roles")
        self.assertEqual(
            self.client.get(f"/admin/growth/experiment/{self.experiment.pk}/change/").status_code,
            200,
        )

    def test_submission_rate_limit(self):
        for _ in range(10):
            self.assertEqual(
                self.client.post(
                    "/api/submissions/", {"url": "https://example.com/"}, format="json"
                ).status_code,
                201,
            )
        self.assertEqual(
            self.client.post(
                "/api/submissions/", {"url": "https://example.com/"}, format="json"
            ).status_code,
            429,
        )

    def test_admin_csrf_login_and_referrer_policy(self):
        get_user_model().objects.create_superuser(
            "csrf-operator", password="test-only-strong-password"
        )
        client = Client(enforce_csrf_checks=True)
        page = client.get("/admin/login/")
        self.assertEqual(page["Referrer-Policy"], "same-origin")
        token = client.cookies["csrftoken"].value
        payload = {
            "username": "csrf-operator",
            "password": "test-only-strong-password",
            "csrfmiddlewaretoken": token,
            "next": "/admin/",
        }
        self.assertEqual(
            client.post(
                "/admin/login/", payload, HTTP_ORIGIN="https://untrusted.example"
            ).status_code,
            403,
        )
        self.assertEqual(
            client.post("/admin/login/", payload, HTTP_ORIGIN="http://localhost:3100").status_code,
            302,
        )

    def test_admin_csv_contains_measured_results_and_escapes_formulas(self):
        self.experiment.name = "=test"
        self.experiment.save()
        user = get_user_model().objects.create_superuser(
            "csv-operator", password="test-only-strong-password"
        )
        self.client.force_login(user)
        response = self.client.post(
            "/admin/growth/experiment/",
            {"action": "export_results", "_selected_action": [self.experiment.pk]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/csv", response["Content-Type"])
        self.assertIn("'=test", response.content.decode("utf-8-sig"))

    def test_invalid_port_is_a_validation_error_in_admin_too(self):
        self.product.url = "https://example.com:99999"
        with self.assertRaises(ValidationError):
            self.product.full_clean()
