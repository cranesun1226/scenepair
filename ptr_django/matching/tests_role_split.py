"""광고주 계정 분리의 정규화·귀속·가드를 검증한다."""

import json
from datetime import timedelta
from io import StringIO
from types import SimpleNamespace

from django.apps import apps
from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.contrib.messages.storage.cookie import CookieStorage
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.db.migrations.state import ProjectState
from django.test import Client, RequestFactory, TestCase, override_settings
from django.utils import timezone

from accounts.models import KakaoIdentity
from accounts.services import unlink_cleanup
from creators.models import Channel, CreatorProfile, OAuthGrant
from matching.admin import BusinessAdmin, BusinessReviewForm
from matching.models import (
    Block,
    BusinessAccount,
    Campaign,
    CampaignMessage,
    CampaignReadCursor,
    ContactPreference,
    MatchOffer,
    Message,
    Notification,
    OperationLog,
    OperatorAlert,
    QuickPhrase,
    Report,
    RoomFile,
    SchedulePlan,
    Settlement,
)
from matching.role_split import prepare_login_emails, split_dual_users

CAMPAIGN = {
    "brand": "검증 브랜드",
    "objective": "검증 목표",
    "audience": "검증 시청자",
    "budget_min": 10000,
    "budget_max": 20000,
    "schedule": "검증 일정",
    "deliverables": "검증 산출물",
    "rights": "검증 활용 범위",
}


class RoleSplitTests(TestCase):
    def make_user(self, username):
        return get_user_model().objects.create_user(username=username)

    def grant(self, user):
        return OAuthGrant.objects.create(
            user=user,
            subject="synthetic",
            scopes=[],
            access_encrypted="x",
            expires_at=timezone.now() + timedelta(hours=1),
        )

    def channel(self, user, youtube_id):
        return Channel.objects.create(
            user=user, grant=self.grant(user), youtube_id=youtube_id,
            next_sync_at=timezone.now(),
        )

    def campaign(self, business):
        return Campaign.objects.create(business=business, **CAMPAIGN)

    def offer(self, business, channel):
        return MatchOffer.objects.create(
            campaign=self.campaign(business),
            channel=channel,
            expires_at=timezone.now() + timedelta(days=7),
        )

    def dual(self, email="manager@brand.example.com"):
        user = self.make_user("dual")
        KakaoIdentity.objects.create(user=user, subject_hash="dual-subject")
        CreatorProfile.objects.create(user=user)
        business = BusinessAccount.objects.create(
            user=user, login_email=email, representative="검증 담당자"
        )
        ContactPreference.objects.create(
            user=user, email=email, email_verified=True
        )
        return user, business

    def test_prepare_normalizes_and_dedupes(self):
        first = self.make_user("first")
        BusinessAccount.objects.create(user=first, login_email="  Manager@Brand.Example.com ")
        second = self.make_user("second")
        dup = BusinessAccount.objects.create(user=second, login_email="manager@brand.example.com")
        third = self.make_user("third")
        BusinessAccount.objects.create(user=third, login_email="")
        notes = prepare_login_emails(apps)
        first_business = BusinessAccount.objects.get(user=first)
        self.assertEqual(first_business.login_email, "manager@brand.example.com")
        dup.refresh_from_db()
        self.assertEqual(dup.login_email, "")
        self.assertTrue(any("duplicate" in note for note in notes))
        self.assertTrue(any("empty=2" in note for note in notes))

    def test_login_email_partial_unique(self):
        BusinessAccount.objects.create(
            user=self.make_user("one"), login_email="same@brand.example.com"
        )
        with transaction.atomic():
            with self.assertRaises(IntegrityError):
                BusinessAccount.objects.create(
                    user=self.make_user("two"), login_email="same@brand.example.com"
                )
        BusinessAccount.objects.create(user=self.make_user("three"), login_email="")
        BusinessAccount.objects.create(user=self.make_user("four"), login_email="")
        self.assertEqual(BusinessAccount.objects.filter(login_email="").count(), 2)

    def test_split_moves_business_records_only(self):
        user, business = self.dual()
        other_channel = self.channel(self.make_user("other"), "other-channel")
        own_channel = self.channel(user, "own-channel")
        business_offer = self.offer(business, other_channel)
        own_offer = self.offer(business, own_channel)
        Notification.objects.create(user=user, surface="business", text="광고주 알림")
        creator_notice = Notification.objects.create(
            user=user, surface="creator", text="인플루언서 알림"
        )
        QuickPhrase.objects.create(user=user, surface="business", text="광고주 문구")
        creator_phrase = QuickPhrase.objects.create(
            user=user, surface="creator", text="인플루언서 문구"
        )
        business_message = Message.objects.create(
            offer=business_offer, author=user, side="business", text="광고주 메시지"
        )
        creator_message = Message.objects.create(
            offer=business_offer, author=user, side="creator", text="인플루언서 메시지"
        )
        consultation = CampaignMessage.objects.create(
            campaign=business_offer.campaign, author=user, side="business", text="상담"
        )
        cursor = CampaignReadCursor.objects.create(
            campaign=business_offer.campaign, user=user
        )
        moved_file = RoomFile.objects.create(
            offer=business_offer, uploader=user, filename="a.pdf", content_type="application/pdf", content=b"a", size=1
        )
        kept_file = RoomFile.objects.create(
            offer=own_offer, uploader=user, filename="b.pdf", content_type="application/pdf", content=b"b", size=1
        )
        plan = SchedulePlan.objects.create(offer=business_offer, version=1, proposed_by=user)
        settlement = Settlement.objects.create(
            offer=business_offer, confirmed_by=user, reported_at=timezone.now()
        )
        report = Report.objects.create(
            reporter=user, reported_user=other_channel.user,
            campaign=business_offer.campaign, reason="SPAM",
        )
        block = Block.objects.create(user=user, blocked_user=other_channel.user)

        notes = split_dual_users(apps)
        self.assertTrue(any("duals=1" in note for note in notes))
        business.refresh_from_db()
        new_user = business.user
        self.assertNotEqual(new_user.pk, user.pk)
        self.assertTrue(new_user.username.startswith("biz_"))
        self.assertEqual(new_user.first_name, "검증 담당자")
        self.assertFalse(new_user.has_usable_password())

        preference = ContactPreference.objects.get(user=new_user)
        self.assertEqual(preference.email, "manager@brand.example.com")
        self.assertTrue(preference.email_verified)
        old_preference = ContactPreference.objects.get(user=user)
        self.assertEqual(old_preference.email, "manager@brand.example.com")

        business_message.refresh_from_db()
        creator_message.refresh_from_db()
        self.assertEqual(business_message.author, new_user)
        self.assertEqual(creator_message.author, user)
        consultation.refresh_from_db()
        cursor.refresh_from_db()
        self.assertEqual(consultation.author, new_user)
        self.assertEqual(cursor.user, new_user)
        moved_file.refresh_from_db()
        kept_file.refresh_from_db()
        self.assertEqual(moved_file.uploader, new_user)
        self.assertEqual(kept_file.uploader, user)
        plan.refresh_from_db()
        settlement.refresh_from_db()
        self.assertEqual(plan.proposed_by, new_user)
        self.assertEqual(settlement.confirmed_by, new_user)
        report.refresh_from_db()
        self.assertEqual(report.reporter, new_user)
        self.assertEqual(
            Notification.objects.filter(user=new_user).count(), 1
        )
        self.assertEqual(
            Notification.objects.filter(user=user).get(), creator_notice
        )
        self.assertEqual(QuickPhrase.objects.filter(user=new_user).count(), 1)
        self.assertEqual(QuickPhrase.objects.filter(user=user).get(), creator_phrase)
        # 차단은 원본을 남기고 광고주 계정에 복제한다.
        self.assertTrue(Block.objects.filter(pk=block.pk, user=user).exists())
        self.assertTrue(
            Block.objects.filter(
                user=new_user, blocked_user=other_channel.user
            ).exists()
        )
        self.assertTrue(
            OperationLog.objects.filter(
                business=business, action="광고주 계정 분리"
            ).exists()
        )
        # 인플루언서 자격은 그대로 남는다.
        self.assertTrue(CreatorProfile.objects.filter(user=user).exists())
        identity = KakaoIdentity.objects.get(user=user)
        self.assertTrue(identity.linked)

    def test_split_runs_on_historical_models(self):
        """마이그레이션의 히스토리 모델(메서드 없음)에서도 분할이 동작한다."""
        user, business = self.dual()
        historical = ProjectState.from_apps(apps).apps
        prepare_login_emails(historical)
        notes = split_dual_users(historical)
        self.assertTrue(any("duals=1" in note for note in notes))
        business.refresh_from_db()
        self.assertNotEqual(business.user.pk, user.pk)
        self.assertFalse(business.user.has_usable_password())
        self.assertTrue(
            ContactPreference.objects.filter(
                user=business.user, email_verified=True
            ).exists()
        )

    def test_split_unlinks_business_only_kakao_and_skips_staff(self):
        solo = self.make_user("solo")
        BusinessAccount.objects.create(user=solo, login_email="solo@brand.example.com")
        solo_identity = KakaoIdentity.objects.create(user=solo, subject_hash="solo-subject")
        staff = self.make_user("staff")
        staff.is_staff = True
        staff.save()
        CreatorProfile.objects.create(user=staff)
        BusinessAccount.objects.create(user=staff, login_email="staff@brand.example.com")
        KakaoIdentity.objects.create(user=staff, subject_hash="staff-subject")
        inactive = self.make_user("inactive")
        inactive.is_active = False
        inactive.save()
        CreatorProfile.objects.create(user=inactive)
        BusinessAccount.objects.create(
            user=inactive, login_email="inactive@brand.example.com"
        )

        notes = split_dual_users(apps)
        solo_identity.refresh_from_db()
        self.assertFalse(solo_identity.linked)
        self.assertIsNotNone(solo_identity.unlinked_at)
        # 스태프·비활성 겸업은 손대지 않고 보고만 한다.
        self.assertEqual(BusinessAccount.objects.get(login_email__startswith="staff").user, staff)
        self.assertEqual(
            BusinessAccount.objects.get(login_email__startswith="inactive").user, inactive
        )
        self.assertTrue(any("skipped" in note for note in notes))

    def test_check_role_separation(self):
        output = StringIO()
        call_command("check_role_separation", stdout=output)
        self.assertEqual(
            json.loads(output.getvalue()),
            {"mixed_role_users": [], "business_kakao_links": []},
        )
        user, _ = self.dual()
        with self.assertRaises(CommandError):
            call_command("check_role_separation", stdout=StringIO())
        split_dual_users(apps)
        output = StringIO()
        call_command("check_role_separation", stdout=output)
        self.assertEqual(
            json.loads(output.getvalue()),
            {"mixed_role_users": [], "business_kakao_links": []},
        )
        self.assertEqual(user.pk, user.pk)

    def test_unlink_keeps_business_login_email(self):
        user, business = self.dual()
        ContactPreference.objects.filter(user=user).update(phone="+821012345678")
        unlink_cleanup(user)
        business.refresh_from_db()
        self.assertEqual(business.login_email, "manager@brand.example.com")
        contact = ContactPreference.objects.get(user=user)
        self.assertEqual((contact.email, contact.phone), ("", ""))

    def test_business_login_rejects_mixed_user(self):
        brand = Client(HTTP_HOST="localhost:3200")
        user, business = self.dual()
        user.set_password("w9Jk#mQ2vLp4xZn7")
        user.save()
        response = brand.post(
            "/api/business/auth/login/",
            json.dumps({"email": business.login_email, "password": "w9Jk#mQ2vLp4xZn7"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"], "ACCOUNT_SEPARATED")
        # 카카오 연결만 있는 광고주도 거부한다.
        CreatorProfile.objects.filter(user=user).delete()
        response = brand.post(
            "/api/business/auth/login/",
            json.dumps({"email": business.login_email, "password": "w9Jk#mQ2vLp4xZn7"}),
            content_type="application/json",
        )
        self.assertEqual(response.json()["error"], "ACCOUNT_SEPARATED")

    @override_settings(MATCHING_EMAIL_ENABLED=True, EMAIL_HOST="smtp.example.com")
    def test_send_password_setup_action(self):
        user, business = self.dual()
        empty_user = self.make_user("empty")
        BusinessAccount.objects.create(user=empty_user, login_email="")
        off_user = self.make_user("off")
        off_user.is_active = False
        off_user.save()
        BusinessAccount.objects.create(
            user=off_user, login_email="off@brand.example.com"
        )
        staff = self.make_user("operator")
        handler = BusinessAdmin(BusinessAccount, AdminSite())
        request = RequestFactory().post("/admin/")
        request.user = staff
        request._messages = CookieStorage(request)
        handler.send_password_setup(request, BusinessAccount.objects.all())
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["manager@brand.example.com"])
        self.assertIn("/reset-password", mail.outbox[0].body)
        self.assertTrue(
            OperationLog.objects.filter(action__contains="비밀번호 설정 메일").exists()
        )

    def test_review_form_validates_login_email(self):
        user, business = self.dual()
        other = self.make_user("other")
        other_business = BusinessAccount.objects.create(
            user=other, login_email="other@brand.example.com"
        )
        form = BusinessReviewForm(
            {"status": "UNVERIFIED", "review_note": "", "login_email": "Other@Brand.Example.com"},
            instance=business,
        )
        self.assertFalse(form.is_valid())
        form = BusinessReviewForm(
            {"status": "UNVERIFIED", "review_note": "", "login_email": "  New@Brand.Example.com "},
            instance=other_business,
        )
        self.assertTrue(form.is_valid())
        form.save()
        other_business.refresh_from_db()
        self.assertEqual(other_business.login_email, "new@brand.example.com")

    @override_settings(SLACK_NOTIFICATIONS_ENABLED=True)
    def test_business_review_status_queues_operator_alert(self):
        _, business = self.dual()
        staff = self.make_user("review-operator")
        request = RequestFactory().post("/admin/")
        request.user = staff
        request._messages = CookieStorage(request)
        business.status = BusinessAccount.Status.NEEDS_INFO
        BusinessAdmin(BusinessAccount, AdminSite()).save_model(
            request,
            business,
            SimpleNamespace(changed_data=["status"]),
            True,
        )
        alert = OperatorAlert.objects.get()
        self.assertEqual(alert.kind, OperatorAlert.Kind.BUSINESS_NEEDS_INFO)
        self.assertEqual(alert.business, business)
        self.assertIsNotNone(business.reviewed_at)
