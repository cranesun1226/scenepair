"""격리 DB에서 가입 확인 전 업무 접근·복구·로그인·경합을 검증한다."""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase, override_settings

from billing.errors import BillingError
from billing.models import CreditEntry, PaymentOrder
from billing.services import apply_payment, confirm_order, create_order
from billing.tests import SETTINGS, payment, setup_account
from compliance.models import LegalAcceptance, LegalDocumentRevision
from compliance.services import legal_state, save_acceptances
from compliance.test_factories import legal_payload, member, purchase_payload
from creators.models import CreatorProfile
from matching.models import BusinessAccount, ContactPreference

from .models import KakaoIdentity
from .signup import completion_url, member_destination
from .tests import IDENTITY


def browser_for(user, side, csrf=False):
    browser = Client(
        HTTP_HOST=f"localhost:{3200 if side == 'business' else 3100}", enforce_csrf_checks=csrf
    )
    browser.force_login(user)
    if side == "business":
        browser.cookies["porturun_business_session"] = browser.cookies[
            "porturun_influencer_session"
        ].value
    return browser


def post(browser, path, data, **kwargs):
    return browser.post(path, json.dumps(data), content_type="application/json", **kwargs)


class SignupGateTests(TestCase):
    def setUp(self):
        self.creator = get_user_model().objects.create_user(username="synthetic-creator")
        CreatorProfile.objects.create(user=self.creator)
        self.business_user = get_user_model().objects.create_user(
            username="synthetic-business", password="synthetic-password-821"
        )
        BusinessAccount.objects.create(
            user=self.business_user, login_email="synthetic@example.test", name="private-company"
        )
        ContactPreference.objects.create(
            user=self.business_user, email="synthetic@example.test", email_verified=True
        )

    def test_both_roles_block_direct_reads_and_writes_before_data_lookup(self):
        for user, side, paths in [
            (self.creator, "creator", ["/api/channels/", "/api/matching/workspace/"]),
            (
                self.business_user,
                "business",
                [
                    "/api/business/workspace/",
                    "/api/business/creators/",
                    "/api/business/credits/wallet/",
                ],
            ),
        ]:
            browser = browser_for(user, side)
            for path in paths:
                for response in [browser.get(path), post(browser, path, {})]:
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.json()["error"], "SIGNUP_REQUIRED")
                    self.assertNotIn("private-company", response.content.decode())
                    self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertEqual(LegalAcceptance.objects.count(), 0)

    def test_pending_sessions_keep_authentication_but_hide_private_profile_data(self):
        for user, side, endpoint in [
            (self.creator, "creator", "/api/auth/me/"),
            (self.business_user, "business", "/api/business/auth/me/"),
        ]:
            data = browser_for(user, side).get(endpoint).json()
            self.assertTrue(data["user"])
            self.assertCountEqual(data["legal_state"]["required"], ["age", "terms"])
            self.assertFalse(data["legal_state"]["analytics_allowed"])
            self.assertIsNone(data["analytics_id"])
            self.assertEqual(data["contact"]["email"], "")
            self.assertNotIn("private-company", json.dumps(data))
            self.assertTrue(data["csrf_token"])
            self.assertFalse(data.get("verified", False))
            self.assertIsNone(data.get("business"))

    def test_missing_document_only_completion_is_explicit_and_idempotent(self):
        save_acceptances(self.creator, {"age": legal_payload()["age"]})
        browser = browser_for(self.creator, "creator")
        self.assertEqual(browser.get("/api/auth/me/").json()["legal_state"]["required"], ["terms"])
        self.assertEqual(LegalAcceptance.objects.filter(user=self.creator).count(), 1)
        result = post(
            browser,
            "/api/account/legal-acceptances/",
            {"documents": {"terms": legal_payload()["terms"]}},
        )
        self.assertEqual(result.json()["required"], [])
        self.assertEqual(browser.get("/api/channels/").status_code, 200)
        self.assertEqual(
            post(
                browser, "/api/account/legal-acceptances/", {"documents": legal_payload()}
            ).status_code,
            200,
        )
        self.assertEqual(LegalAcceptance.objects.filter(user=self.creator).count(), 2)
        self.assertEqual(member_destination(self.creator, "/?tab=market"), "/?tab=market")

    def test_stale_version_hash_and_latest_revocation_block_both_tabs(self):
        for user, side, endpoint in [
            (self.creator, "creator", "/api/channels/"),
            (self.business_user, "business", "/api/business/workspace/"),
        ]:
            member(user)
            tabs = [browser_for(user, side), browser_for(user, side)]
            for change in [{"version": "old"}, {"content_hash": "0" * 64}, {"accepted": False}]:
                payload = legal_payload()["terms"]
                LegalAcceptance.objects.create(
                    user=user,
                    document="terms",
                    **{
                        **{
                            "version": payload["version"],
                            "content_hash": payload["hash"],
                            "accepted": True,
                        },
                        **change,
                    },
                )
                for tab in tabs:
                    self.assertEqual(tab.get(endpoint).json()["error"], "SIGNUP_REQUIRED")
                save_acceptances(user, {"terms": payload})
                self.assertNotEqual(tabs[0].get(endpoint).json().get("error"), "SIGNUP_REQUIRED")

    def test_invalid_confirmation_does_not_unlock(self):
        browser = browser_for(self.creator, "creator")
        for documents in [
            {},
            {"age": {**legal_payload()["age"], "accepted": False}},
            {"terms": {**legal_payload()["terms"], "hash": "0" * 64}},
        ]:
            self.assertIn(
                post(
                    browser, "/api/account/legal-acceptances/", {"documents": documents}
                ).status_code,
                [200, 400],
            )
            self.assertEqual(browser.get("/api/channels/").json()["error"], "SIGNUP_REQUIRED")
        self.assertFalse(LegalAcceptance.objects.filter(user=self.creator, accepted=True).exists())

    def test_completion_needs_csrf_authentication_and_matching_role(self):
        browser = browser_for(self.creator, "creator", csrf=True)
        token = browser.get("/api/auth/me/").json()["csrf_token"]
        data = {"documents": legal_payload()}
        self.assertEqual(
            post(
                browser, "/api/account/legal-acceptances/", data, HTTP_X_CSRFTOKEN="invalid"
            ).status_code,
            403,
        )
        self.assertEqual(
            post(
                browser, "/api/account/legal-acceptances/", data, HTTP_X_CSRFTOKEN=token
            ).status_code,
            200,
        )
        self.assertEqual(
            post(
                Client(HTTP_HOST="localhost:3100"), "/api/account/legal-acceptances/", data
            ).status_code,
            401,
        )
        wrong_role = browser_for(self.creator, "business")
        self.assertIsNone(wrong_role.get("/api/business/auth/me/").json()["user"])
        self.assertEqual(post(wrong_role, "/api/account/legal-acceptances/", data).status_code, 401)
        self.assertEqual(wrong_role.get("/api/business/creators/").status_code, 401)

    @override_settings(MATCHING_EMAIL_ENABLED=False)
    def test_policy_health_support_logout_and_existing_payment_recovery_are_reachable(self):
        for user, side, logout_path in [
            (self.creator, "creator", "/api/auth/logout/"),
            (self.business_user, "business", "/api/business/auth/logout/"),
        ]:
            browser = browser_for(user, side)
            self.assertEqual(browser.get("/api/legal/").status_code, 200)
            self.assertEqual(browser.get("/api/health/").status_code, 200)
            self.assertEqual(
                post(
                    browser,
                    "/api/account/support-cases/",
                    {"kind": "PRIVACY", "reason": "synthetic privacy request"},
                ).status_code,
                201,
            )
            self.assertEqual(post(browser, logout_path, {}).status_code, 200)
            self.assertIsNone(
                browser.get(
                    "/api/business/auth/me/" if side == "business" else "/api/auth/me/"
                ).json()["user"]
            )
        browser = browser_for(self.business_user, "business")
        for suffix in ["", "confirm/", "recover/", "refunds/"]:
            response = (
                post(
                    browser,
                    f"/api/business/credits/orders/00000000-0000-0000-0000-000000000001/{suffix}",
                    {},
                )
                if suffix
                else browser.get(
                    "/api/business/credits/orders/00000000-0000-0000-0000-000000000001/"
                )
            )
            self.assertNotEqual(response.json().get("error"), "SIGNUP_REQUIRED")
        response = post(
            browser, "/api/business/auth/password-reset/", {"email": "synthetic@example.test"}
        )
        self.assertEqual(response.json()["error"], "EMAIL_UNAVAILABLE")

    def test_relogin_keeps_pending_state_without_backfill(self):
        browser = browser_for(self.business_user, "business")
        post(browser, "/api/business/auth/logout/", {})
        response = post(
            browser,
            "/api/business/auth/login/",
            {"email": "synthetic@example.test", "password": "synthetic-password-821"},
        )
        self.assertEqual(response.status_code, 200)
        target = parse_qs(urlsplit(response.json()["stamp_url"]).query)["next"][0]
        self.assertTrue(target.startswith("http://localhost:3200/signup/complete?"))
        self.assertEqual(browser.get("/api/business/creators/").json()["error"], "SIGNUP_REQUIRED")
        self.assertFalse(LegalAcceptance.objects.exists())

    def test_completion_targets_reject_external_and_recursive_returns(self):
        for target in [
            "https://evil.example",
            "//evil.example",
            "/\\evil.example",
            "/%5cevil",
            "/signup/complete?next=/signup/complete",
            "/reset-password?token=private",
            "/api/business/workspace/",
            "/%0aevil",
        ]:
            self.assertEqual(parse_qs(urlsplit(completion_url(target)).query)["next"], ["/"])
        self.assertEqual(
            parse_qs(urlsplit(completion_url("/connect?notice=old&tab=channel")).query)["next"],
            ["/connect?tab=channel"],
        )


@override_settings(
    KAKAO_APP_ID="123",
    KAKAO_REST_API_KEY="synthetic-rest",
    KAKAO_CLIENT_SECRET="synthetic-secret",
    KAKAO_IDENTITY_HMAC_KEY="synthetic-hmac-at-least-32-characters",
)
class SignupCallbackTests(TestCase):
    def begin(self, browser, documents=None):
        values = {"next": "/connect"}
        if documents is not None:
            values["legal_acceptances"] = json.dumps(documents)
        response = browser.post("/api/auth/kakao/start/", values)
        self.assertEqual(response.status_code, 302)
        return parse_qs(urlsplit(response.url).query)["state"][0]

    def finish(self, browser, state):
        with patch("accounts.views.kakao.exchange_code", return_value=IDENTITY):
            return browser.get("/api/auth/kakao/callback/", {"state": state, "code": "synthetic"})

    def test_new_social_account_needs_documents_before_creation(self):
        browser = Client(HTTP_HOST="localhost:3100")
        self.assertIn("LEGAL_REQUIRED", self.finish(browser, self.begin(browser)).url)
        self.assertFalse(get_user_model().objects.exists())
        self.assertFalse(LegalAcceptance.objects.exists())
        with patch("accounts.views.kakao.validate_signup_terms", return_value=[]):
            response = self.finish(browser, self.begin(browser, legal_payload()))
        self.assertEqual(response.status_code, 302)
        user = get_user_model().objects.get()
        self.assertEqual(legal_state(user)["required"], [])
        self.assertFalse(legal_state(user)["analytics_consent"])
        self.assertEqual(browser.get("/api/channels/").status_code, 200)

    def test_existing_social_login_resumes_only_completion_and_repeated_callback_is_safe(self):
        user = get_user_model().objects.create_user(username="synthetic-existing")
        CreatorProfile.objects.create(user=user)
        KakaoIdentity.objects.create(user=user, subject_hash=IDENTITY["subject_hash"])
        browser = Client(HTTP_HOST="localhost:3100")
        response = self.finish(browser, self.begin(browser))
        target = parse_qs(urlsplit(response.url).query)["next"][0]
        self.assertTrue(target.startswith("http://localhost:3100/signup/complete?"))
        self.assertEqual(browser.get("/api/channels/").json()["error"], "SIGNUP_REQUIRED")
        self.assertFalse(LegalAcceptance.objects.exists())
        self.assertEqual(self.finish(browser, "already-consumed").status_code, 302)
        self.assertTrue(browser.get("/api/auth/me/").json()["user"])
        self.assertFalse(LegalAcceptance.objects.exists())


class SignupConcurrentTests(TransactionTestCase):
    def test_two_tabs_accept_once_without_optional_consent(self):
        user = get_user_model().objects.create_user(username="synthetic-two-tabs")
        CreatorProfile.objects.create(user=user)
        tabs = [browser_for(user, "creator"), browser_for(user, "creator")]
        barrier = Barrier(2)

        def submit(browser):
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                return post(
                    browser, "/api/account/legal-acceptances/", {"documents": legal_payload()}
                ).status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            self.assertEqual(list(executor.map(submit, tabs)), [200, 200])
        self.assertEqual(LegalAcceptance.objects.filter(user=user).count(), 2)
        self.assertEqual(legal_state(user)["required"], [])
        self.assertFalse(legal_state(user)["analytics_consent"])
        for tab in tabs:
            self.assertEqual(tab.get("/api/channels/").status_code, 200)


# 기존 주문의 승인·환불은 가입 보완과 독립적으로 처리한다. 신규 거래는 막는다.


@override_settings(**SETTINGS)
class SignupPaymentRecoveryTests(TestCase):
    def setUp(self):
        setup_account(self)
        self.order = create_order(
            self.business,
            {"quantity": 2, "client_key": str(uuid.uuid4()), "purchase": purchase_payload()},
        )
        save_acceptances(self.user, {"terms": {**legal_payload()["terms"], "accepted": False}})
        self.endpoint = f"/api/business/credits/orders/{self.order.pk}/"

    def legacy_order(self, **extra):
        return PaymentOrder.objects.create(
            wallet=self.wallet, client_key=uuid.uuid4(), quantity=1, amount=1000, **extra
        )

    def test_legacy_created_without_any_consent_cannot_initiate_approval(self):
        LegalAcceptance.objects.filter(user=self.user).delete()
        order = self.legacy_order()
        with patch("billing.toss.confirm") as confirm, patch("billing.toss.lookup") as lookup:
            response = post(
                self.client,
                f"/api/business/credits/orders/{order.pk}/confirm/",
                {"payment_key": payment(order)["paymentKey"], "amount": order.amount},
            )
            self.assertEqual(response.status_code, 403)
            self.assertEqual(response.json()["error"], "PURCHASE_CONFIRMATION_REQUIRED")
            # 같은 경계는 middleware를 거치지 않는 서비스 호출에도 적용한다.
            with self.assertRaises(BillingError) as caught:
                confirm_order(self.business, order.pk, payment(order)["paymentKey"], order.amount)
            self.assertEqual(caught.exception.code, "PURCHASE_CONFIRMATION_REQUIRED")
            confirm.assert_not_called()
            lookup.assert_not_called()
        order.refresh_from_db()
        self.assertEqual(order.status, "CREATED")
        self.assertFalse(order.payment_key_hash or order.payment_key_encrypted or order.paid_at)
        self.assertFalse(CreditEntry.objects.exists())
        self.assertFalse(LegalAcceptance.objects.filter(user=self.user).exists())

    def test_completed_signup_does_not_backfill_legacy_purchase_evidence(self):
        member(self.user)
        order = self.legacy_order()
        with patch("billing.toss.confirm") as confirm:
            response = post(
                self.client,
                f"/api/business/credits/orders/{order.pk}/confirm/",
                {"payment_key": payment(order)["paymentKey"], "amount": order.amount},
            )
            self.assertEqual(response.status_code, 403)
            confirm.assert_not_called()
        order.refresh_from_db()
        self.assertFalse(
            order.purchase_version or order.purchase_hash or order.terms_version or order.terms_hash
        )
        self.assertFalse(CreditEntry.objects.exists())

    def test_partial_unknown_or_mismatched_document_evidence_cannot_approve(self):
        fields = ("purchase_version", "purchase_hash", "terms_version", "terms_hash")
        original = {field: getattr(self.order, field) for field in fields}
        broken = [{field: ""} for field in fields] + [{field: "unknown"} for field in fields]
        with patch("billing.toss.confirm") as confirm, patch("billing.toss.lookup") as lookup:
            for change in broken:
                with self.subTest(change=change):
                    PaymentOrder.objects.filter(pk=self.order.pk).update(**{**original, **change})
                    response = post(
                        self.client,
                        self.endpoint + "confirm/",
                        {
                            "payment_key": payment(self.order)["paymentKey"],
                            "amount": self.order.amount,
                        },
                    )
                    self.assertEqual(response.status_code, 403)
            confirm.assert_not_called()
            lookup.assert_not_called()
        self.assertFalse(CreditEntry.objects.exists())

    def test_archived_document_snapshot_finishes_existing_checkout(self):
        from compliance.content import DOCUMENTS

        changes = {}
        for document in ("purchase", "terms"):
            version, content_hash = "synthetic-prior", "a" * 64
            LegalDocumentRevision.objects.create(
                document=document,
                version=version,
                content_hash=content_hash,
                content=DOCUMENTS[document],
            )
            changes[document + "_version"], changes[document + "_hash"] = version, content_hash
        PaymentOrder.objects.filter(pk=self.order.pk).update(**changes)
        with patch("billing.toss.confirm", return_value=payment(self.order)) as confirm:
            response = post(
                self.client,
                self.endpoint + "confirm/",
                {"payment_key": payment(self.order)["paymentKey"], "amount": self.order.amount},
            )
            self.assertEqual(response.json()["order"]["status"], "PAID")
            confirm.assert_called_once()

    def test_legacy_prior_attempt_only_looks_up_and_credits_real_approval_once(self):
        from billing import toss

        order = self.legacy_order(status="CONFIRMING")
        key = payment(order)["paymentKey"]
        order.payment_key_hash, order.payment_key_encrypted = toss.key_hash(key), toss.encrypt(key)
        order.save()
        endpoint = f"/api/business/credits/orders/{order.pk}/confirm/"
        pending = {**payment(order), "status": "IN_PROGRESS"}
        with (
            patch("billing.toss.confirm") as confirm,
            patch("billing.toss.lookup", side_effect=[pending, payment(order)]) as lookup,
        ):
            first = post(self.client, endpoint, {"payment_key": key, "amount": order.amount})
            self.assertEqual(first.json()["order"]["status"], "CONFIRMING")
            self.assertFalse(CreditEntry.objects.exists())
            for _ in range(2):
                self.assertEqual(
                    post(
                        self.client, endpoint, {"payment_key": key, "amount": order.amount}
                    ).json()["order"]["status"],
                    "PAID",
                )
            confirm.assert_not_called()
            self.assertEqual(lookup.call_count, 2)
        self.assertEqual(CreditEntry.objects.filter(order=order, kind="TOPUP").count(), 1)
        order.refresh_from_db()
        self.assertFalse(
            order.purchase_version or order.purchase_hash or order.terms_version or order.terms_hash
        )

    def test_legacy_real_approval_without_local_attempt_recovers_and_refunds(self):
        order = self.legacy_order()
        endpoint = f"/api/business/credits/orders/{order.pk}/"
        with (
            patch("billing.toss.confirm") as confirm,
            patch("billing.toss.lookup", return_value=payment(order)),
        ):
            self.assertEqual(
                post(self.client, endpoint + "recover/", {}).json()["order"]["status"], "PAID"
            )
            self.assertEqual(
                post(
                    self.client,
                    endpoint + "confirm/",
                    {"payment_key": payment(order)["paymentKey"], "amount": order.amount},
                ).status_code,
                200,
            )
            with patch("billing.toss.cancel", return_value=payment(order, canceled=1000)):
                response = post(
                    self.client,
                    endpoint + "refunds/",
                    {"quantity": 1, "client_key": str(uuid.uuid4())},
                )
                self.assertEqual(response.json()["refund"]["status"], "DONE")
            confirm.assert_not_called()
        self.assertEqual(CreditEntry.objects.filter(order=order, kind="TOPUP").count(), 1)

    def test_legacy_lookup_failure_never_falls_back_to_new_approval(self):
        from billing import toss

        order = self.legacy_order(status="CONFIRMING")
        key = payment(order)["paymentKey"]
        order.payment_key_hash, order.payment_key_encrypted = toss.key_hash(key), toss.encrypt(key)
        order.save()
        with (
            patch("billing.toss.confirm") as confirm,
            patch(
                "billing.toss.lookup", side_effect=toss.ProviderFailure("PROVIDER_TIMEOUT", True)
            ) as lookup,
        ):
            result = confirm_order(self.business, order.pk, key, order.amount)
            self.assertEqual(result.status, "CONFIRMING")
            self.assertEqual(result.error_code, "PROVIDER_TIMEOUT")
            confirm.assert_not_called()
            lookup.assert_called_once()
        self.assertFalse(CreditEntry.objects.exists())
        order.refresh_from_db()
        self.assertEqual(order.payment_key_hash, toss.key_hash(key))
        self.assertFalse(
            order.purchase_version or order.purchase_hash or order.terms_version or order.terms_hash
        )

    def test_legacy_paid_order_confirm_remains_idempotent(self):
        order = self.legacy_order()
        apply_payment(order.pk, payment(order))
        with patch("billing.toss.confirm") as confirm, patch("billing.toss.lookup") as lookup:
            result = confirm_order(
                self.business, order.pk, payment(order)["paymentKey"], order.amount
            )
            self.assertEqual(result.status, "PAID")
            confirm.assert_not_called()
            lookup.assert_not_called()
        self.assertEqual(CreditEntry.objects.filter(order=order, kind="TOPUP").count(), 1)

    def test_recovery_does_not_create_order_or_supply_and_preserves_owner_checks(self):
        stranger = get_user_model().objects.create_user(username="synthetic-stranger")
        BusinessAccount.objects.create(user=stranger)
        other = browser_for(stranger, "business")
        for suffix in ["confirm/", "recover/", "refunds/"]:
            with (
                patch("billing.toss.confirm") as confirm,
                patch("billing.toss.lookup") as lookup,
                patch("billing.toss.cancel") as cancel,
            ):
                response = post(
                    other,
                    self.endpoint + suffix,
                    {
                        "payment_key": payment(self.order)["paymentKey"],
                        "amount": self.order.amount,
                        "quantity": 1,
                        "client_key": str(uuid.uuid4()),
                    },
                )
                self.assertEqual(response.status_code, 404)
                confirm.assert_not_called()
                lookup.assert_not_called()
                cancel.assert_not_called()
        self.assertEqual(other.get(self.endpoint).status_code, 404)
        self.assertEqual(self.client.get(self.endpoint).status_code, 200)
        for path in [
            "/api/business/credits/orders/",
            "/api/business/credits/unlock-quotes/",
            "/api/business/credits/unlock-quotes/00000000-0000-0000-0000-000000000001/confirm/",
        ]:
            self.assertEqual(post(self.client, path, {}).json()["error"], "SIGNUP_REQUIRED")
        self.assertEqual(PaymentOrder.objects.count(), 1)
        self.assertEqual(CreditEntry.objects.count(), 0)

    def test_only_prior_owned_checkout_can_finish_once_and_refund_without_new_supply(self):
        with patch("billing.toss.confirm", return_value=payment(self.order)) as provider:
            for _ in range(2):
                response = post(
                    self.client,
                    self.endpoint + "confirm/",
                    {"payment_key": payment(self.order)["paymentKey"], "amount": self.order.amount},
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["order"]["status"], "PAID")
            self.assertEqual(provider.call_count, 1)
        self.assertEqual(CreditEntry.objects.filter(kind="TOPUP").count(), 1)
        with patch("billing.toss.lookup", return_value=payment(self.order)):
            self.assertEqual(post(self.client, self.endpoint + "recover/", {}).status_code, 200)
        with (
            patch("billing.toss.lookup", return_value=payment(self.order)),
            patch("billing.toss.cancel", return_value=payment(self.order, canceled=1000)),
        ):
            response = post(
                self.client,
                self.endpoint + "refunds/",
                {"quantity": 1, "client_key": str(uuid.uuid4())},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["refund"]["status"], "DONE")
        self.assertEqual(PaymentOrder.objects.count(), 1)
        from compliance.models import SupplyPurchase

        self.assertEqual(SupplyPurchase.objects.count(), 0)
