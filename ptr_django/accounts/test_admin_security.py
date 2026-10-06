"""실제 HTTP로 MFA, 우회, 복구, 세션 경계, 권한, 감사·경보를 검증한다."""

import io
import time
from datetime import timedelta
from unittest.mock import patch

import pyotp
from django.conf import settings
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, RequestFactory, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.admin_alerts import dispatch_security_alerts
from accounts.admin_security import (
    audit,
    client_ip,
    digest,
    encrypt_secret,
    new_recovery_codes,
    reserve_auth_attempt,
    revoke_sessions,
)
from accounts.models import AdminAuditEvent, AdminCredential
from accounts.operator_roles import OPERATIONS_VIEWER
from config.admin_test_utils import force_admin_login


class AdminSecurityTests(TestCase):
    def setUp(self):
        self.secret = pyotp.random_base32()
        self.password = "private-operating-password-876"
        self.user = get_user_model().objects.create_user(
            username="security-operator", password=self.password, is_staff=True
        )
        self.credential = AdminCredential.objects.create(
            user=self.user, secret=encrypt_secret(self.secret), confirmed_at=timezone.now()
        )
        self.index = reverse("admin:index")
        self.login_url = reverse("admin:login")
        self.mfa_url = reverse("admin:security_mfa")

    def password_login(self, client=None, **extra):
        return (client or self.client).post(
            self.login_url, {"username": self.user.username, "password": self.password, **extra}
        )

    def factor(self, client=None, token=None):
        return (client or self.client).post(
            self.mfa_url, {"token": token or pyotp.TOTP(self.secret).now()}
        )

    def test_password_is_only_pending_and_mfa_is_required_on_every_endpoint(self):
        self.assertEqual(self.password_login().status_code, 302)
        for url in (
            self.index,
            reverse("admin:operations_search"),
            reverse("admin:password_change"),
            reverse("admin:app_list", args=["auth"]),
        ):
            self.assertEqual(self.client.get(url).status_code, 302, url)
        self.assertRedirects(self.factor(), self.index)
        self.assertEqual(self.client.get(self.index).status_code, 200)
        self.assertFalse(AdminAuditEvent.objects.filter(event="password_failed").exists())
        self.assertTrue(AdminAuditEvent.objects.filter(event="login_succeeded").exists())

    def test_recent_login_skips_reauth_form_and_does_not_consume_factor_again(self):
        self.password_login()
        self.factor()
        credential = AdminCredential.objects.get(user=self.user)
        last_step = credential.last_step
        destination = reverse("admin:auth_user_changelist")
        url = reverse("admin:security_reauth")
        self.assertRedirects(
            self.client.get(url, {"next": destination}), destination, fetch_redirect_response=False
        )
        self.assertRedirects(
            self.client.post(url, {"next": destination}), destination, fetch_redirect_response=False
        )
        credential.refresh_from_db()
        self.assertEqual(credential.last_step, last_step)
        self.assertFalse(AdminAuditEvent.objects.filter(event="reauth_succeeded").exists())
        self.assertRedirects(self.client.get(url, {"next": "https://evil.invalid"}), self.index)

    def test_old_login_compatibility_route_does_not_request_or_consume_factor(self):
        self.password_login()
        self.factor()
        store = self.admin_session()
        marker = store["admin_auth"]
        marker["started"] -= 301
        marker["reauth"] = 0  # 이전 슬롯이 저장한 시각은 추가 인증 조건이 아니다.
        store["admin_auth"] = marker
        store.save()
        before = dict(marker)
        credential = AdminCredential.objects.get(user=self.user)
        last_step = credential.last_step
        destination = reverse("admin:auth_user_changelist")
        response = self.client.get(reverse("admin:security_reauth"), {"next": destination})
        self.assertRedirects(response, destination, fetch_redirect_response=False)
        after = self.admin_session()["admin_auth"]
        self.assertEqual(after["started"], before["started"])
        self.assertEqual(after["reauth"], 0)
        credential.refresh_from_db()
        self.assertEqual(credential.last_step, last_step)
        self.assertFalse(AdminAuditEvent.objects.filter(event__startswith="reauth_").exists())

    def test_staff_portal_cookie_cannot_authenticate_admin(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.index).status_code, 302)
        self.assertFalse(self.client.cookies.get(settings.ADMIN_SESSION_COOKIE_NAME).value)

    def test_admin_cookie_and_csrf_are_separate_and_scoped(self):
        client = Client(enforce_csrf_checks=True)
        response = client.get(self.login_url)
        csrf_cookie = response.cookies[settings.ADMIN_CSRF_COOKIE_NAME]
        self.assertEqual(csrf_cookie["path"], self.index)
        self.assertEqual(
            client.post(
                self.login_url, {"username": self.user.username, "password": self.password}
            ).status_code,
            403,
        )
        result = client.post(
            self.login_url,
            {
                "username": self.user.username,
                "password": self.password,
                "csrfmiddlewaretoken": csrf_cookie.value,
            },
        )
        self.assertEqual(result.status_code, 302)
        cookie = result.cookies[settings.ADMIN_SESSION_COOKIE_NAME]
        self.assertEqual(cookie["path"], self.index)
        self.assertTrue(cookie["httponly"])
        self.assertNotIn(settings.SESSION_COOKIE_NAME, result.cookies)
        self.assertIn("no-store", result["Cache-Control"])

    def test_factor_cannot_be_replayed_across_clients_and_recovery_is_single_use(self):
        token = pyotp.TOTP(self.secret).now()
        self.password_login()
        self.assertEqual(self.factor(token=token).status_code, 302)
        other = Client()
        self.password_login(other)
        self.assertEqual(self.factor(other, token).status_code, 200)
        self.assertEqual(other.get(self.index).status_code, 302)
        codes, hashes = new_recovery_codes()
        self.credential.recovery_hashes = hashes
        self.credential.save(update_fields=["recovery_hashes"])
        self.assertEqual(self.factor(other, codes[0]).status_code, 302)
        self.assertEqual(self.client.get(self.index).status_code, 302)
        third = Client()
        self.password_login(third)
        self.assertEqual(self.factor(third, codes[0]).status_code, 200)
        self.assertTrue(
            AdminAuditEvent.objects.filter(event="recovery_used", alert_status="PENDING").exists()
        )

    def test_enrollment_requires_valid_out_of_band_code_and_expires(self):
        self.credential.confirmed_at = None
        self.credential.secret = ""
        self.credential.enrollment_hash = digest("enroll", "separate-enrollment-code")
        self.credential.enrollment_expires_at = timezone.now() + timedelta(minutes=30)
        self.credential.save()
        self.password_login(next="https://evil.invalid")
        response = self.client.post(self.mfa_url, {"invitation": "wrong"})
        self.assertNotContains(response, "ops-mfa-qr")
        self.assertEqual(
            self.client.post(self.mfa_url, {"invitation": "separate-enrollment-code"}).status_code,
            302,
        )
        response = self.client.get(self.mfa_url)
        secret = response.context["setup_secret"]
        response = self.client.post(self.mfa_url, {"token": pyotp.TOTP(secret).now()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["recovery_codes"]), 10)
        self.credential.refresh_from_db()
        self.assertNotEqual(self.credential.secret, secret)
        self.assertFalse(self.credential.enrollment_hash)
        for code in response.context["recovery_codes"]:
            self.assertNotIn(code, str(self.credential.recovery_hashes))
        self.assertEqual(response.context["continue_url"], self.index)
        self.assertEqual(self.client.get(self.index).status_code, 200)

    def test_pending_login_is_invalid_after_password_reset_or_timeout(self):
        self.password_login()
        self.user.set_password("new-password-unique")
        self.user.save()
        self.assertRedirects(self.factor(), self.login_url)
        self.user.set_password(self.password)
        self.user.save()
        self.password_login()
        with patch(
            "accounts.admin_auth_views.time.time",
            return_value=time.time() + settings.ADMIN_PENDING_SECONDS + 1,
        ):
            self.assertRedirects(self.factor(), self.login_url)

    def test_idle_absolute_expiry_and_revocation(self):
        for field, age in (
            ("seen", settings.ADMIN_IDLE_SECONDS),
            ("started", settings.ADMIN_ABSOLUTE_SECONDS),
        ):
            force_admin_login(self.client, self.user)
            store = self.admin_session()
            state = store["admin_auth"]
            state[field] -= age + 1
            store["admin_auth"] = state
            store.save()
            self.assertEqual(self.client.get(self.index).status_code, 302)
        force_admin_login(self.client, self.user)
        revoke_sessions(self.user, reason="offboarding")
        self.assertEqual(self.client.get(self.index).status_code, 302)

    def admin_session(self):
        from importlib import import_module

        return import_module(settings.SESSION_ENGINE).SessionStore(
            session_key=self.client.cookies[settings.ADMIN_SESSION_COOKIE_NAME].value
        )

    @override_settings(ADMIN_ACCOUNT_ATTEMPTS=2, ADMIN_IP_ATTEMPTS=5)
    def test_rate_limit_applies_to_account_across_ip_and_ip_across_account(self):
        for remote in ("192.0.2.1", "192.0.2.2"):
            response = self.client.post(
                self.login_url,
                {"username": self.user.username, "password": "invalid"},
                REMOTE_ADDR=remote,
            )
            self.assertEqual(response.status_code, 200)
        response = self.client.post(
            self.login_url,
            {"username": self.user.username, "password": self.password},
            REMOTE_ADDR="192.0.2.3",
        )
        self.assertEqual(response.status_code, 429)
        self.assertGreater(int(response["Retry-After"]), 0)
        for i in range(6):
            response = self.client.post(
                self.login_url,
                {"username": f"other-{i}", "password": "invalid"},
                REMOTE_ADDR="192.0.2.4",
            )
        self.assertEqual(response.status_code, 429)
        self.assertEqual(AdminAuditEvent.objects.filter(event="login_throttled").count(), 2)

    def test_untrusted_forwarded_address_is_ignored(self):
        request = RequestFactory().get(
            self.index, REMOTE_ADDR="192.0.2.1", HTTP_X_FORWARDED_FOR="198.51.100.4"
        )
        with override_settings(TRUST_PROXY=False):
            self.assertEqual(client_ip(request), "192.0.2.1")
        with override_settings(TRUST_PROXY=True):
            self.assertEqual(client_ip(request), "198.51.100.4")

    def test_read_only_operator_cannot_post_any_mutating_action(self):
        self.user.groups.add(Group.objects.get(name=OPERATIONS_VIEWER))
        force_admin_login(self.client, self.user)
        request = RequestFactory().get(self.index)
        request.user = self.user
        for model, handler in admin.site._registry.items():
            if handler.has_view_permission(request) and not handler.has_change_permission(request):
                for name, action in handler.get_actions(request).items():
                    self.assertEqual(action[0].allowed_permissions, ["view"], (model, name))
        victim = get_user_model().objects.create_user(username="victim")
        for action in ("force_logout", "withdraw_member", "force_withdraw_member"):
            with (
                patch("accounts.admin.invalidate_sessions") as invalidation,
                patch("accounts.admin.withdraw_user") as withdrawal,
            ):
                self.client.post(
                    reverse("admin:auth_user_changelist"),
                    {
                        "action": action,
                        "_selected_action": [str(victim.pk)],
                        "confirm_action": action,
                        "operation_reason": "policy",
                        "select_across": "1",
                    },
                )
                invalidation.assert_not_called()
                withdrawal.assert_not_called()
        victim.refresh_from_db()
        self.assertTrue(victim.is_active)

    def test_old_mfa_session_sensitive_action_still_requires_reason(self):
        self.user.is_superuser = True
        self.user.save()
        self.password_login()
        self.factor()
        victim = get_user_model().objects.create_user(username="victim")
        url = reverse("admin:auth_user_changelist")
        payload = {
            "action": "force_logout",
            "_selected_action": [str(victim.pk)],
            "confirm_action": "force_logout",
        }
        with patch("accounts.admin.invalidate_sessions") as invalidation:
            self.assertEqual(self.client.post(url, payload).status_code, 200)
            invalidation.assert_not_called()
            store = self.admin_session()
            state = store["admin_auth"]
            state["started"] -= 301
            state["reauth"] = 0
            store["admin_auth"] = state
            store.save()
            payload["operation_reason"] = "incident"
            self.assertEqual(self.client.post(url, payload).status_code, 302)
            invalidation.assert_called_once_with(victim.pk)

    def test_sensitive_post_rejects_missing_mfa_expired_revoked_and_csrf(self):
        self.user.is_superuser = True
        self.user.save()
        victim = get_user_model().objects.create_user(username="protected-victim")
        url = reverse("admin:auth_user_changelist")
        payload = {
            "action": "force_logout",
            "_selected_action": str(victim.pk),
            "confirm_action": "force_logout",
            "operation_reason": "incident",
        }
        with patch("accounts.admin.invalidate_sessions") as invalidation:
            self.password_login()
            self.assertEqual(self.client.post(url, payload).status_code, 302)
            for field, age in (
                ("seen", settings.ADMIN_IDLE_SECONDS),
                ("started", settings.ADMIN_ABSOLUTE_SECONDS),
                ("version", 1),
            ):
                with self.subTest(field=field):
                    force_admin_login(self.client, self.user)
                    store = self.admin_session()
                    marker = store["admin_auth"]
                    marker[field] -= age + 1
                    store["admin_auth"] = marker
                    store.save()
                    self.assertEqual(self.client.post(url, payload).status_code, 302)
            csrf_client = Client(enforce_csrf_checks=True)
            force_admin_login(csrf_client, self.user)
            self.assertEqual(csrf_client.post(url, payload).status_code, 403)
            invalidation.assert_not_called()

    def test_old_mfa_session_password_change_keeps_current_password_validation(self):
        self.password_login()
        self.factor()
        store = self.admin_session()
        marker = store["admin_auth"]
        marker["started"] -= 301
        marker["reauth"] = 0
        store["admin_auth"] = marker
        store.save()
        url = reverse("admin:password_change")
        self.assertEqual(self.client.get(url).status_code, 200)
        new_password = "changed-operating-password-987"
        payload = {
            "old_password": "wrong",
            "new_password1": new_password,
            "new_password2": new_password,
        }
        self.assertEqual(self.client.post(url, payload).status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.password))
        payload["old_password"] = self.password
        self.assertEqual(self.client.post(url, payload).status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new_password))
        self.assertTrue(AdminAuditEvent.objects.filter(event="password_changed").exists())

    def test_audit_contains_no_raw_login_or_ip_and_alerts_deduplicate(self):
        self.client.post(
            self.login_url,
            {"username": "private-email@example.invalid", "password": "private-password"},
            REMOTE_ADDR="192.0.2.8",
        )
        events = str(list(AdminAuditEvent.objects.values()))
        self.assertNotIn("private-email", events)
        self.assertNotIn("private-password", events)
        self.assertNotIn("192.0.2.8", events)
        with self.assertRaises(ValueError):
            audit("free text is forbidden")

    @override_settings(
        ADMIN_SECURITY_ALERTS_ENABLED=True,
        SLACK_BOT_TOKEN="test-token",
        SLACK_SECURITY_CHANNEL_ID="test-channel",
    )
    def test_alert_outbox_retries_without_leaking_auth_values(self):
        event = audit("mfa_reset", actor=self.user, reason="recovery")
        with patch("accounts.admin_alerts.requests.post") as post:
            post.return_value.status_code = 200
            post.return_value.json.return_value = {"ok": True}
            dispatch_security_alerts()
            dispatch_security_alerts()
            post.assert_called_once()
            payload = post.call_args.kwargs["json"]
            self.assertNotIn(self.user.username, payload["text"])
            self.assertEqual(payload["client_msg_id"], str(event.pk))
        event.refresh_from_db()
        self.assertEqual(event.alert_status, "SENT")

    @override_settings(DEBUG=True)
    def test_recovery_command_revokes_existing_sessions_and_rotates_invitation(self):
        force_admin_login(self.client, self.user)
        output = io.StringIO()
        call_command(
            "admin_operator",
            "recover",
            username=self.user.username,
            actor="operator-a",
            reason="recovery",
            stdout=output,
        )
        self.credential.refresh_from_db()
        self.assertIsNone(self.credential.confirmed_at)
        self.assertFalse(self.credential.secret)
        self.assertFalse(self.credential.recovery_hashes)
        self.assertTrue(self.credential.enrollment_hash)
        self.assertEqual(self.client.get(self.index).status_code, 302)
        self.assertNotIn(
            output.getvalue().strip().splitlines()[-1], str(list(AdminAuditEvent.objects.values()))
        )

    @override_settings(DEBUG=False, ADMIN_SECURITY_ALERTS_ENABLED=False)
    def test_production_operator_provisioning_requires_alert_setup(self):
        with self.assertRaises(CommandError):
            call_command(
                "admin_operator",
                "create",
                username="new-operator",
                actor="operator-a",
                reason="policy",
                role="manager",
            )

    def test_expired_enrollment_and_missing_mfa_record_never_open_admin(self):
        self.credential.confirmed_at = None
        self.credential.enrollment_hash = digest("enroll", "expired")
        self.credential.enrollment_expires_at = timezone.now() - timedelta(seconds=1)
        self.credential.save()
        self.password_login()
        response = self.client.post(self.mfa_url, {"invitation": "expired"})
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "ops-mfa-qr")
        self.assertEqual(self.client.get(self.index).status_code, 302)
        self.credential.delete()
        self.assertEqual(self.password_login().status_code, 200)
        self.assertEqual(self.client.get(self.index).status_code, 302)

    def test_regular_manager_cannot_force_withdraw_or_view_security_audit(self):
        from accounts.operator_roles import OPERATIONS_MANAGER

        self.user.groups.add(Group.objects.get(name=OPERATIONS_MANAGER))
        force_admin_login(self.client, self.user)
        request = RequestFactory().get(self.index)
        request.user = self.user
        self.assertNotIn(
            "force_withdraw_member", admin.site._registry[get_user_model()].get_actions(request)
        )
        self.assertEqual(
            self.client.get(reverse("admin:accounts_adminauditevent_changelist")).status_code, 403
        )

    @override_settings(DEBUG=True)
    def test_provisioning_is_individual_and_never_converts_a_customer_account(self):
        output = io.StringIO()
        with patch(
            "accounts.management.commands.admin_operator.getpass.getpass",
            return_value="unique-initial-password-998",
        ):
            call_command(
                "admin_operator",
                "create",
                username="new-manager",
                actor="ops-a",
                reason="policy",
                role="manager",
                stdout=output,
            )
        user = get_user_model().objects.get(username="new-manager")
        self.assertTrue(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertFalse(user.has_perm("accounts.force_withdraw_member"))
        self.assertIsNone(user.admincredential.confirmed_at)
        with self.assertRaises(CommandError):
            call_command(
                "admin_operator",
                "create",
                username="new-manager",
                actor="ops-a",
                reason="policy",
                role="emergency",
                stdout=output,
            )
        call_command(
            "admin_operator",
            "disable",
            username="new-manager",
            actor="ops-a",
            reason="offboarding",
            stdout=output,
        )
        user.refresh_from_db()
        self.assertFalse(user.is_active)

    def test_readiness_gate_rejects_no_active_operators(self):
        get_user_model().objects.filter(is_staff=True).update(is_active=False)
        with self.assertRaises(CommandError):
            call_command("admin_security_check", gate=True, stdout=io.StringIO())

    @override_settings(
        ADMIN_SECURITY_ALERTS_ENABLED=True,
        SLACK_BOT_TOKEN="test-token",
        SLACK_SECURITY_CHANNEL_ID="test-channel",
    )
    def test_malformed_alert_response_keeps_outbox_and_worker_available(self):
        event = audit("mfa_reset", actor=self.user, reason="recovery")
        with patch("accounts.admin_alerts.requests.post") as post:
            post.return_value.status_code = 200
            post.return_value.json.return_value = ["unexpected"]
            dispatch_security_alerts()
        event.refresh_from_db()
        self.assertEqual(event.alert_status, "PENDING")
        self.assertEqual(event.alert_attempts, 1)

    @override_settings(
        ADMIN_SECURITY_ALERTS_ENABLED=True,
        SLACK_BOT_TOKEN="test-token",
        SLACK_SECURITY_CHANNEL_ID="test-channel",
    )
    def test_readiness_gate_rejects_failed_security_alert_delivery(self):
        self.user.is_superuser = True
        self.user.save(update_fields=["is_superuser"])
        self.credential.emergency = True
        self.credential.save(update_fields=["emergency"])
        call_command("admin_security_check", gate=True, stdout=io.StringIO())
        AdminAuditEvent.objects.create(event="mfa_reset", alert_status="FAILED")
        with self.assertRaises(CommandError):
            call_command("admin_security_check", gate=True, stdout=io.StringIO())

    def test_user_password_hash_is_never_rendered_for_operator_roles(self):
        from accounts.operator_roles import OPERATIONS_MANAGER

        target = get_user_model().objects.create_user(
            username="hash-target", password="never-expose-this-password"
        )
        for role in (OPERATIONS_VIEWER, OPERATIONS_MANAGER):
            self.user.groups.set([Group.objects.get(name=role)])
            force_admin_login(self.client, self.user)
            response = self.client.get(reverse("admin:auth_user_change", args=[target.pk]))
            self.assertContains(response, "설정됨")
            self.assertNotContains(response, target.password)
            self.assertNotContains(response, "pbkdf2_sha256")

    def test_old_mfa_session_privilege_change_requires_reason_and_revokes_target(self):
        self.user.is_superuser = True
        self.user.save()
        target = get_user_model().objects.create_user(username="privilege-target", is_staff=True)
        target_client = Client()
        force_admin_login(target_client, target)
        force_admin_login(self.client, self.user)
        url = reverse("admin:auth_user_change", args=[target.pk])
        data = {
            "username": target.username,
            "is_staff": "on",
            "is_active": "on",
            "is_superuser": "on",
            "date_joined_0": "2026-09-28",
            "date_joined_1": "12:00:00",
            "_save": "저장",
        }
        self.assertEqual(self.client.post(url, data).status_code, 200)
        target.refresh_from_db()
        self.assertFalse(target.is_superuser)
        store = self.admin_session()
        state = store["admin_auth"]
        state["started"] -= 301
        state["reauth"] = 0
        store["admin_auth"] = state
        store.save()
        data["operation_reason"] = "policy"
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302, getattr(response, "context", None))
        target.refresh_from_db()
        self.assertTrue(target.is_superuser)
        self.assertEqual(target_client.get(self.index).status_code, 302)
        self.assertTrue(
            AdminAuditEvent.objects.filter(event="privileges_changed", reason="policy").exists()
        )

    @override_settings(
        ADMIN_SECURITY_ALERTS_ENABLED=True, SLACK_BOT_TOKEN="test", SLACK_SECURITY_CHANNEL_ID="test"
    )
    def test_failed_alert_retries_only_after_explicit_recovery(self):
        import requests

        event = audit("mfa_reset", actor=self.user, reason="recovery")
        with patch("accounts.admin_alerts.requests.post", side_effect=requests.Timeout):
            for _ in range(5):
                AdminAuditEvent.objects.filter(pk=event.pk).update(
                    alert_after=timezone.now() - timedelta(seconds=1)
                )
                dispatch_security_alerts()
        event.refresh_from_db()
        self.assertEqual(event.alert_status, "FAILED")
        call_command(
            "admin_security_alerts",
            str(event.pk),
            actor="ops-a",
            reason="incident",
            stdout=io.StringIO(),
        )
        event.refresh_from_db()
        self.assertEqual(event.alert_status, "PENDING")
        self.assertEqual(event.alert_attempts, 0)
        with self.assertRaises(CommandError):
            call_command(
                "admin_security_alerts",
                str(event.pk),
                actor="ops-a",
                reason="incident",
                stdout=io.StringIO(),
            )


class AdminConcurrencyTests(TransactionTestCase):
    def test_parallel_factor_accepts_only_one_request(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        from django.db import close_old_connections, transaction

        from accounts.admin_security import consume_factor

        secret = pyotp.random_base32()
        user = get_user_model().objects.create_user(username="parallel-operator", is_staff=True)
        credential = AdminCredential.objects.create(
            user=user, secret=encrypt_secret(secret), confirmed_at=timezone.now()
        )
        token = pyotp.TOTP(secret).now()
        barrier = Barrier(2)

        def verify():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                with transaction.atomic():
                    row = AdminCredential.objects.select_for_update().get(pk=credential.pk)
                    return consume_factor(row, token)
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: verify(), range(2)))
        self.assertEqual(results.count("totp"), 1)
        self.assertEqual(results.count(None), 1)

    @override_settings(ADMIN_ACCOUNT_ATTEMPTS=1, ADMIN_IP_ATTEMPTS=20)
    def test_parallel_login_cannot_exceed_account_budget(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        from django.db import close_old_connections

        barrier = Barrier(2)

        def attempt(number):
            close_old_connections()
            try:
                request = RequestFactory().post("/", REMOTE_ADDR=f"192.0.2.{number + 1}")
                barrier.wait(timeout=10)
                return reserve_auth_attempt(request, "same-account")
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, range(2)))
        self.assertEqual(results.count(0), 1)
        self.assertEqual(sum(result > 0 for result in results), 1)
