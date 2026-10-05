"""운영 센터의 경로 전환과 인증·CSRF 경계를 검증한다."""

from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse

from accounts.models import AdminCredential
from config.admin_route import ADMIN_PATH, is_admin_path
from config.analytics import posthog_request_filter


class AdminRouteTests(TestCase):
    def test_old_paths_are_not_redirected_or_disclosed(self):
        for path in ["/admin", "/admin/", "/admin/login/", "/admin/operations/search/"]:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 404)
                self.assertNotIn("Location", response.headers)

    def test_new_prefix_and_missing_slash(self):
        self.assertEqual(reverse("admin:index"), "/" + ADMIN_PATH)
        response = self.client.get("/" + ADMIN_PATH.rstrip("/"))
        self.assertRedirects(
            response, reverse("admin:index"), status_code=301, fetch_redirect_response=False
        )

    def test_anonymous_deep_link_preserves_safe_next(self):
        path = reverse("admin:operations_search") + "?q=test"
        response = self.client.get(path)
        self.assertEqual(response.status_code, 302)
        destination = urlsplit(response.headers["Location"])
        self.assertEqual(destination.path, reverse("admin:login"))
        self.assertEqual(parse_qs(destination.query)["next"], [path])

    def test_login_page_is_not_indexed_or_cached(self):
        response = self.client.get(reverse("admin:login"))
        self.assertContains(response, '<meta name="robots" content="noindex, nofollow">')
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    def test_admin_csrf_failure_remains_403_on_each_surface(self):
        for host in ["localhost:3000", "localhost:3100", "localhost:3200"]:
            with self.subTest(host=host):
                response = Client(enforce_csrf_checks=True, HTTP_HOST=host).post(
                    reverse("admin:login"), {"username": "operator", "password": "invalid"}
                )
                self.assertEqual(response.status_code, 403)
                self.assertNotIn("Location", response.headers)

    def test_non_staff_and_inactive_staff_cannot_enter(self):
        for username, flags in [
            ("member", {}),
            ("disabled-operator", {"is_staff": True, "is_active": False}),
        ]:
            user = get_user_model().objects.create_user(username=username, **flags)
            client = Client()
            client.force_login(user)
            with self.subTest(username=username):
                for path in [reverse("admin:index"), reverse("admin:operations_search")]:
                    response = client.get(path)
                    self.assertEqual(response.status_code, 302)
                    self.assertEqual(
                        urlsplit(response.headers["Location"]).path, reverse("admin:login")
                    )

    def test_staff_login_and_logout_use_new_prefix_and_reject_external_next(self):
        user = get_user_model().objects.create_user(
            username="route-operator", password="test-password", is_staff=True
        )
        AdminCredential.objects.create(user=user)
        response = self.client.post(
            reverse("admin:login"),
            {
                "username": "route-operator",
                "password": "test-password",
                "next": "https://untrusted.example/",
            },
        )
        self.assertRedirects(response, reverse("admin:security_mfa"))
        self.assertEqual(self.client.post(reverse("admin:logout")).status_code, 302)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 302)

    def test_analytics_exclusion_has_exact_path_boundary(self):
        factory = RequestFactory()
        for path in [
            "/" + ADMIN_PATH.rstrip("/"),
            reverse("admin:index"),
            reverse("admin:operations_search"),
        ]:
            self.assertTrue(is_admin_path(path))
            self.assertFalse(posthog_request_filter(factory.get(path)))
        for path in ["/vhxnfjsqnwkehlwk!public/", "/api/example/"]:
            self.assertFalse(is_admin_path(path))
            self.assertFalse(posthog_request_filter(factory.get(path)))
