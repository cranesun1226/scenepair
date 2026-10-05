"""통합 가입의 보존·검증·세션 경계 및 첫 이용의 멱등성을 검증한다."""

from importlib import import_module
from unittest.mock import patch

from django.conf import settings
from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.test import Client, RequestFactory, override_settings

from matching.admin import BusinessAdmin, BusinessReviewForm
from matching.models import BusinessAccount, ContactPreference, OperatorAlert
from matching.tests_business_auth import EMAIL, PASSWORD, BusinessAuthTests

SessionStore = import_module(settings.SESSION_ENGINE).SessionStore

APPLICATION = {
    "name": "테스트 광고주",
    "website": "https://example.com",
    "representative": "테스트 담당자",
    "contact_phone": "010-1234-5678",
    "registration_number": "622-33-01831",
    "registered_representative": "합성 대표자",
}


@override_settings(MATCHING_EMAIL_ENABLED=True, EMAIL_HOST="smtp.example.com")
class BusinessEnrollmentTests(BusinessAuthTests):
    def apply(self, application=None):
        return self.post(
            "/api/business/auth/signup/",
            {
                "email": EMAIL,
                "password": PASSWORD,
                "application": APPLICATION if application is None else application,
            },
        )

    def test_application_is_saved_before_email_and_queues_once_after_verification(self):
        self.assertEqual(self.apply().status_code, 201)
        business = BusinessAccount.objects.get()
        self.assertEqual(business.status, "UNVERIFIED")
        self.assertEqual(business.contact_phone, "01012345678")
        self.assertEqual(business.contact_email, EMAIL)
        me = self.brand.get("/api/business/auth/me/").json()
        self.assertIsNone(me["user"])
        self.assertEqual(me["pending_enrollment"]["email"], EMAIL)
        self.assertEqual(self.post("/api/business/auth/enrollment/continue/", {}).status_code, 403)
        self.assertEqual(self.brand.get("/api/business/creators/").status_code, 401)
        uid, token = self.link_params("/api/business/auth/verify-email/")
        response = self.brand.get("/api/business/auth/verify-email/", {"uid": uid, "token": token})
        self.assertIn("/stamp?", response.url)
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        business.refresh_from_db()
        self.assertEqual(business.status, "WAITLIST")
        requested_at = business.waitlist_requested_at
        self.assertIsNotNone(requested_at)
        me = self.brand.get("/api/business/auth/me/").json()
        self.assertIsNotNone(me["user"])
        self.assertIsNone(me["pending_enrollment"])
        self.assertEqual(self.brand.get("/api/business/creators/").status_code, 403)
        self.brand.get("/api/business/auth/verify-email/", {"uid": uid, "token": token})
        business.refresh_from_db()
        self.assertEqual(business.waitlist_requested_at, requested_at)

    @override_settings(
        SLACK_NOTIFICATIONS_ENABLED=True,
        SLACK_BOT_TOKEN="xoxb-test",
        SLACK_SIGNUP_CHANNEL_ID="C123OPS",
    )
    def test_operational_slack_alerts_follow_waitlist_resubmission_and_start(self):
        self.apply()
        uid, token = self.link_params("/api/business/auth/verify-email/")
        self.brand.get("/api/business/auth/verify-email/", {"uid": uid, "token": token})
        business = BusinessAccount.objects.get()
        self.assertEqual(
            list(OperatorAlert.objects.values_list("kind", flat=True)),
            [OperatorAlert.Kind.BUSINESS_WAITLIST],
        )

        self.brand.get("/api/business/auth/verify-email/", {"uid": uid, "token": token})
        self.assertEqual(OperatorAlert.objects.count(), 1)
        BusinessAccount.objects.filter(pk=business.pk).update(status="NEEDS_INFO")
        self.post(
            "/api/business/waitlist/",
            {**APPLICATION, "contact_email": EMAIL},
        )
        business.refresh_from_db()
        self.assertEqual(
            list(OperatorAlert.objects.order_by("created_at").values_list("kind", flat=True)),
            [
                OperatorAlert.Kind.BUSINESS_WAITLIST,
                OperatorAlert.Kind.BUSINESS_RESUBMITTED,
            ],
        )

        business.status = BusinessAccount.Status.REVIEW_APPROVED
        business.save(update_fields=["status", "updated_at"])
        self.post("/api/business/onboarding/complete/", {})
        self.assertEqual(
            OperatorAlert.objects.order_by("created_at").last().kind,
            OperatorAlert.Kind.BUSINESS_STARTED,
        )

    def test_phone_and_complete_profile_required_without_partial_account(self):
        for phone in ["", "12", "abcdef"]:
            self.assertEqual(self.apply({**APPLICATION, "contact_phone": phone}).status_code, 400)
        self.assertEqual(self.apply({}).status_code, 400)
        self.assertEqual(self.apply("bad").status_code, 400)
        self.assertEqual(get_user_model().objects.count(), 0)

    def test_email_failure_rolls_back_application(self):
        with patch(
            "matching.business_auth.send_link", side_effect=RuntimeError("mail unavailable")
        ):
            self.assertEqual(self.apply().status_code, 503)
        self.assertEqual(BusinessAccount.objects.count(), 0)

    def test_other_browser_verification_does_not_log_in_and_original_can_continue(self):
        self.apply()
        uid, token = self.link_params("/api/business/auth/verify-email/")
        other = Client(HTTP_HOST="localhost:3200")
        other.get("/api/business/auth/verify-email/", {"uid": uid, "token": token})
        self.assertIsNone(other.get("/api/business/auth/me/").json()["user"])
        self.assertEqual(other.post("/api/business/auth/enrollment/continue/").status_code, 403)
        self.assertEqual(self.post("/api/business/auth/enrollment/continue/", {}).status_code, 200)
        self.assertIsNotNone(self.brand.get("/api/business/auth/me/").json()["user"])

    def test_email_change_requires_session_and_password_and_invalidates_old_link(self):
        self.apply()
        uid, token = self.link_params("/api/business/auth/verify-email/")
        path = "/api/business/auth/enrollment/email/"
        other = Client(HTTP_HOST="localhost:3200")
        self.assertEqual(other.post(path).status_code, 403)
        self.assertEqual(
            self.post(path, {"email": "new@example.com", "password": "wrong"}).status_code, 401
        )
        self.assertEqual(
            self.post(path, {"email": "new@example.com", "password": PASSWORD}).status_code, 200
        )
        self.assertIn(
            "INVALID_VERIFY_LINK",
            self.brand.get("/api/business/auth/verify-email/", {"uid": uid, "token": token}).url,
        )
        business = BusinessAccount.objects.get()
        self.assertEqual(business.login_email, "new@example.com")
        self.assertEqual(business.contact_phone, "01012345678")
        self.assertFalse(ContactPreference.objects.get().email_verified)
        uid, token = self.link_params("/api/business/auth/verify-email/")
        self.brand.get("/api/business/auth/verify-email/", {"uid": uid, "token": token})
        business.refresh_from_db()
        self.assertEqual(business.status, "WAITLIST")

    def test_unverified_application_cannot_be_approved_in_admin(self):
        self.apply()
        form = BusinessReviewForm(
            data={
                "status": "REVIEW_APPROVED",
                "review_note": "전화 확인 완료",
                "login_email": EMAIL,
            },
            instance=BusinessAccount.objects.get(),
        )
        self.assertFalse(form.is_valid())
        self.assertIn("이메일 확인", str(form.errors))

    def test_admin_cannot_approve_while_changing_login_email(self):
        self.apply()
        uid, token = self.link_params("/api/business/auth/verify-email/")
        self.brand.get("/api/business/auth/verify-email/", {"uid": uid, "token": token})
        business = BusinessAccount.objects.get()
        approved = BusinessReviewForm(
            data={
                "status": "REVIEW_APPROVED",
                "review_note": "전화 확인 완료",
                "login_email": EMAIL,
            },
            instance=business,
        )
        self.assertTrue(approved.is_valid())
        changed = BusinessReviewForm(
            data={
                "status": "REVIEW_APPROVED",
                "review_note": "전화 확인 완료",
                "login_email": "fixed@example.com",
            },
            instance=business,
        )
        self.assertFalse(changed.is_valid())
        self.assertIn("이메일 확인", str(changed.errors))

    def test_admin_email_correction_resets_verification_and_stale_links(self):
        self.apply()
        uid, token = self.link_params("/api/business/auth/verify-email/")
        self.brand.get("/api/business/auth/verify-email/", {"uid": uid, "token": token})
        business = BusinessAccount.objects.get()
        staff = get_user_model().objects.create_user(username="ops", is_staff=True)
        request = RequestFactory().post("/vhxnfjsqnwkehlwk!/")
        request.user = staff
        form = BusinessReviewForm(
            data={
                "status": "WAITLIST",
                "review_note": "주소 정정",
                "login_email": "fixed@example.com",
            },
            instance=business,
        )
        self.assertTrue(form.is_valid())
        BusinessAdmin(BusinessAccount, AdminSite()).save_model(
            request, form.save(commit=False), form, True
        )
        business.refresh_from_db()
        self.assertEqual(business.login_email, "fixed@example.com")
        preference = ContactPreference.objects.get(user=business.user)
        self.assertEqual(preference.email, "fixed@example.com")
        self.assertFalse(preference.email_verified)
        # 이전 주소로 발송한 링크는 새 주소의 소유 증명으로 재사용되지 않는다.
        bounced = self.brand.get("/api/business/auth/verify-email/", {"uid": uid, "token": token})
        self.assertIn("INVALID_VERIFY_LINK", bounced.url)
        self.assertEqual(
            self.post(
                "/api/business/auth/login/",
                {"email": "fixed@example.com", "password": PASSWORD},
            ).status_code,
            403,
        )
        # 새 주소로 다시 확인하면 로그인과 심사가 이어진다.
        self.post("/api/business/auth/verify-email/resend/", {"email": "fixed@example.com"})
        uid, token = self.link_params("/api/business/auth/verify-email/")
        self.brand.get("/api/business/auth/verify-email/", {"uid": uid, "token": token})
        business.refresh_from_db()
        self.assertTrue(ContactPreference.objects.get(user=business.user).email_verified)
        self.assertEqual(
            self.post(
                "/api/business/auth/login/",
                {"email": "fixed@example.com", "password": PASSWORD},
            ).status_code,
            200,
        )

    def test_pending_browser_cannot_sign_in_after_password_reset(self):
        self.apply()
        self.post("/api/business/auth/password-reset/", {"email": EMAIL})
        uid, token = self.link_params("/reset-password")
        self.post(
            "/api/business/auth/password-reset/confirm/",
            {
                "uid": uid,
                "token": token,
                "new_password": "new-Q7wE2rT9yU4i",
            },
        )
        self.assertIsNone(self.brand.get("/api/business/auth/me/").json()["pending_enrollment"])
        self.assertEqual(self.post("/api/business/auth/enrollment/continue/", {}).status_code, 403)

    def test_expired_enrollment_cannot_continue_or_change_email(self):
        self.apply()
        session = SessionStore(self.brand.cookies["porturun_business_session"].value)
        session["business_enrollment"] = {**session["business_enrollment"], "expires": 0}
        session.save()
        uid, token = self.link_params("/api/business/auth/verify-email/")
        Client(HTTP_HOST="localhost:3200").get(
            "/api/business/auth/verify-email/", {"uid": uid, "token": token}
        )
        self.assertIsNone(self.brand.get("/api/business/auth/me/").json()["pending_enrollment"])
        self.assertEqual(self.post("/api/business/auth/enrollment/continue/", {}).status_code, 403)
        self.assertEqual(
            self.post(
                "/api/business/auth/enrollment/email/",
                {
                    "email": "new@example.com",
                    "password": PASSWORD,
                },
            ).status_code,
            403,
        )

    def test_enrollment_mutations_require_csrf(self):
        self.apply()
        browser = Client(HTTP_HOST="localhost:3200", enforce_csrf_checks=True)
        browser.cookies = self.brand.cookies
        for path in ["auth/enrollment/continue/", "auth/enrollment/email/", "onboarding/complete/"]:
            response = browser.post(f"/api/business/{path}", HTTP_X_CSRFTOKEN="stale")
            self.assertEqual(response.status_code, 403)
            self.assertEqual(response.json()["error"], "CSRF_EXPIRED")

    def test_needs_info_resubmission_keeps_account_and_clears_old_review(self):
        self.apply()
        uid, token = self.link_params("/api/business/auth/verify-email/")
        self.brand.get("/api/business/auth/verify-email/", {"uid": uid, "token": token})
        business = BusinessAccount.objects.get()
        BusinessAccount.objects.filter(pk=business.pk).update(
            status="NEEDS_INFO", review_note="광고주 사이트를 확인해 주세요."
        )
        self.assertEqual(
            self.post(
                "/api/business/waitlist/",
                {
                    **APPLICATION,
                    "website": "https://updated.example.com",
                    "contact_email": EMAIL,
                },
            ).status_code,
            200,
        )
        business.refresh_from_db()
        self.assertEqual(business.status, "WAITLIST")
        self.assertEqual(business.review_note, "")
        self.assertEqual(business.website, "https://updated.example.com")
        self.assertEqual(business.contact_phone, "01012345678")
        self.assertEqual(BusinessAccount.objects.count(), 1)

    def test_waitlist_edit_preserves_queue_and_start_requires_approval(self):
        self.apply()
        uid, token = self.link_params("/api/business/auth/verify-email/")
        self.brand.get("/api/business/auth/verify-email/", {"uid": uid, "token": token})
        business = BusinessAccount.objects.get()
        requested_at = business.waitlist_requested_at
        response = self.post("/api/business/waitlist/", {**APPLICATION, "contact_email": EMAIL})
        self.assertEqual(response.status_code, 200)
        business.refresh_from_db()
        self.assertEqual(business.waitlist_requested_at, requested_at)
        self.assertEqual(self.post("/api/business/onboarding/complete/", {}).status_code, 403)
        business.status = "REVIEW_APPROVED"
        business.save()
        self.assertTrue(
            self.brand.get("/api/business/auth/me/").json()["business"]["needs_onboarding"]
        )
        self.assertEqual(self.post("/api/business/onboarding/complete/", {}).status_code, 200)
        business.refresh_from_db()
        started_at = business.started_at
        self.post("/api/business/onboarding/complete/", {})
        business.refresh_from_db()
        self.assertEqual(business.started_at, started_at)
        self.assertFalse(
            self.brand.get("/api/business/auth/me/").json()["business"]["needs_onboarding"]
        )
