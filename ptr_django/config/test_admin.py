"""운영 센터의 등록 범위, 안전장치, 도메인 작업을 검증한다."""

from datetime import timedelta
from types import SimpleNamespace

from django.apps import apps
from django.contrib import admin
from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.messages.storage.cookie import CookieStorage
from django.core.exceptions import PermissionDenied
from django.forms import modelform_factory
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.admin import KakaoIdentityAdmin, MemberAdmin
from accounts.models import KakaoIdentity
from accounts.operator_roles import OPERATIONS_MANAGER, OPERATIONS_VIEWER, sync_operator_roles
from creators.admin import ChannelAdmin, OAuthGrantAdmin, SyncJobAdmin
from creators.models import Channel, MetricSnapshot, OAuthGrant, SyncJob, Video
from matching.admin import (
    BriefAdmin,
    BusinessAdmin,
    CampaignAdmin,
    CampaignAdminForm,
    NotificationAdmin,
    OfferAdmin,
    OperatorAlertAdmin,
    PublicationAdmin,
    SettlementAdmin,
    SubmissionAdmin,
)
from matching.models import (
    Brief,
    BusinessAccount,
    Campaign,
    CollaborationPrice,
    CollaborationProfile,
    MatchOffer,
    Message,
    Notification,
    OperationLog,
    OperatorAlert,
    Publication,
    RoomFile,
    Settlement,
    Submission,
)


class AdminFixtureMixin:
    def setUp(self):
        self.operator = get_user_model().objects.create_superuser(
            username="admin-test-operator", password="test-password"
        )
        self.business_user = get_user_model().objects.create_user(username="admin-test-business")
        self.creator_user = get_user_model().objects.create_user(username="admin-test-creator")
        self.business = BusinessAccount.objects.create(
            user=self.business_user,
            name="운영 테스트 광고주",
            website="https://business.example.test",
            representative="담당자",
            login_email="business@example.test",
            contact_phone="01000000000",
            contact_email="business@example.test",
            status=BusinessAccount.Status.REVIEW_APPROVED,
            consented_at=timezone.now(),
        )
        self.channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="admin-test-channel",
            metadata={"title": "운영 테스트 채널", "subscriber_count": "12000"},
            status=Channel.Status.CONNECTED,
            next_sync_at=timezone.now(),
        )
        profile = CollaborationProfile.objects.create(
            channel=self.channel, available=True, consented_at=timezone.now()
        )
        CollaborationPrice.objects.create(
            profile=profile, ppl_type="PLANNED", amount=500000
        )
        self.campaign = Campaign.objects.create(
            business=self.business,
            title="운영 테스트 캠페인",
            brand="테스트 브랜드",
            objective="인지도",
            audience="전체",
            budget_min=1_000_000,
            budget_max=2_000_000,
            schedule="협의",
            deliverables="영상 1편",
            rights="3개월",
            status=Campaign.Status.AGREED,
            mode=Campaign.Mode.OPERATOR,
        )
        self.offer = MatchOffer.objects.create(
            campaign=self.campaign,
            channel=self.channel,
            status=MatchOffer.Status.CONFIRMED,
            proposed_fee_min=1_200_000, proposed_fee_max=1_200_000,
            final_terms="운영 테스트 조건",
            terms_version=1,
            business_approved_version=1,
            creator_approved_version=1,
            confirmed_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=7),
        )

    def request(self, data=None):
        request = RequestFactory().post("/admin/", data or {})
        request.user = self.operator
        request._messages = CookieStorage(request)
        return request


class AdminCoverageTests(AdminFixtureMixin, TestCase):
    def test_site_change_needs_explicit_operator_confirmation(self):
        self.business.pending_website = "https://updated.example.test"
        self.business.save(update_fields=["pending_website"])
        handler = BusinessAdmin(BusinessAccount, AdminSite())
        queryset = BusinessAccount.objects.filter(pk=self.business.pk)
        preview = handler.approve_website_change(self.request(), queryset)
        self.assertEqual(preview.template_name, "admin/confirm_action.html")
        self.business.refresh_from_db()
        self.assertEqual(self.business.website, "https://business.example.test")

        handler.approve_website_change(
            self.request({"confirm_action": "approve_website_change"}), queryset
        )
        self.business.refresh_from_db()
        self.assertEqual(self.business.website, "https://updated.example.test")
        self.assertEqual(self.business.pending_website, "")
        self.assertTrue(OperationLog.objects.filter(action="광고주 사이트 변경 승인", business=self.business).exists())
        self.assertTrue(Notification.objects.filter(user=self.business_user, target="profile").exists())

    def test_type_prices_are_viewable_but_immutable_for_operator_roles(self):
        sync_operator_roles(using="default")
        handler = admin.site._registry[CollaborationPrice]
        for group in [OPERATIONS_MANAGER, OPERATIONS_VIEWER]:
            user = get_user_model().objects.create_user(username=f"price-{group}", is_staff=True)
            user.groups.add(Group.objects.get(name=group))
            request = self.request()
            request.user = user
            self.assertTrue(handler.has_view_permission(request))
            self.assertFalse(handler.has_add_permission(request))
            self.assertFalse(handler.has_change_permission(request))
            self.assertFalse(handler.has_delete_permission(request))

    def test_pitch_campaign_admin_rejects_publication_and_operator_mode(self):
        self.campaign.origin, self.campaign.mode, self.campaign.status = "PITCH", "DIRECT", "RECEIVED"
        self.campaign.published_at = None
        self.campaign.save()
        form_class = modelform_factory(Campaign, form=CampaignAdminForm, fields=["status", "mode", "published_at"])
        for changes in [{"published_at": timezone.now()}, {"mode": "OPERATOR"}]:
            form = form_class({"status": "RECEIVED", "mode": "DIRECT", **changes}, instance=self.campaign)
            self.assertFalse(form.is_valid())
            self.assertIn("역제안 전용 요청", str(form.errors))

    def test_every_service_model_is_registered(self):
        service_models = [
            model
            for model in apps.get_models()
            if model._meta.app_label in {"accounts", "creators", "matching"} and model._meta.label != "matching.Block"
        ]
        missing = [model._meta.label for model in service_models if model not in admin.site._registry]
        self.assertEqual(missing, [])

    def test_core_objects_cannot_be_deleted_from_admin(self):
        for model in [BusinessAccount, Campaign, MatchOffer, Channel, OperationLog]:
            with self.subTest(model=model._meta.label):
                handler = admin.site._registry[model]
                self.assertFalse(handler.has_delete_permission(self.request(), None))
                self.assertNotIn("delete_selected", handler.get_actions(self.request()))

    def test_oauth_tokens_are_never_exposed_as_admin_fields(self):
        grant = OAuthGrant.objects.create(
            user=self.creator_user,
            subject="google-subject",
            scopes=["scope"],
            access_encrypted="secret-access-token",
            refresh_encrypted="secret-refresh-token",
            expires_at=timezone.now() + timedelta(hours=1),
        )
        handler = OAuthGrantAdmin(OAuthGrant, AdminSite())
        self.assertNotIn("access_encrypted", handler.fields)
        self.assertNotIn("refresh_encrypted", handler.fields)
        client = Client()
        client.force_login(self.operator)
        response = client.get(reverse("admin:creators_oauthgrant_change", args=[grant.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "secret-access-token")
        self.assertNotContains(response, "secret-refresh-token")

    def test_campaign_operator_choices_only_include_active_staff(self):
        active_staff = get_user_model().objects.create_user(
            username="active-staff", is_staff=True
        )
        get_user_model().objects.create_user(username="ordinary-member")
        get_user_model().objects.create_user(
            username="inactive-staff", is_staff=True, is_active=False
        )
        handler = CampaignAdmin(Campaign, AdminSite())
        field = handler.formfield_for_foreignkey(
            Campaign._meta.get_field("operator"), self.request()
        )
        self.assertIn(active_staff, field.queryset)
        self.assertIn(self.operator, field.queryset)
        self.assertEqual(
            set(field.queryset.values_list("username", flat=True)),
            {"active-staff", "admin-test-operator"},
        )

    def test_member_withdraw_action_requires_confirmation(self):
        handler = MemberAdmin(get_user_model(), AdminSite())
        response = handler.withdraw_member(
            self.request(), get_user_model().objects.filter(pk=self.creator_user.pk)
        )
        self.assertEqual(response.template_name, "admin/confirm_action.html")
        self.assertEqual(response.context_data["object_count"], 1)
        self.creator_user.refresh_from_db()
        self.assertTrue(self.creator_user.is_active)

    def test_force_logout_requires_confirmation(self):
        handler = MemberAdmin(get_user_model(), AdminSite())
        response = handler.force_logout(
            self.request(), get_user_model().objects.filter(pk=self.creator_user.pk)
        )
        self.assertEqual(response.template_name, "admin/confirm_action.html")
        self.assertFalse(response.context_data["danger"])

    def test_member_actions_protect_current_and_superuser_accounts(self):
        handler = MemberAdmin(get_user_model(), AdminSite())
        handler.withdraw_member(
            self.request({"confirm_action": "withdraw_member"}),
            get_user_model().objects.filter(pk=self.operator.pk),
        )
        self.operator.refresh_from_db()
        self.assertTrue(self.operator.is_active)

    def test_non_superuser_operator_cannot_escalate_privileges_or_reset_password(self):
        staff = get_user_model().objects.create_user(username="limited-operator", is_staff=True)
        request = self.request()
        request.user = staff
        handler = MemberAdmin(get_user_model(), AdminSite())
        readonly = handler.get_readonly_fields(request, self.creator_user)
        self.assertTrue(
            {
                "username",
                "password",
                "is_active",
                "is_staff",
                "is_superuser",
                "groups",
                "user_permissions",
            }.issubset(
                set(readonly)
            )
        )
        with self.assertRaises(PermissionDenied):
            handler.user_change_password(request, str(self.creator_user.pk))
        self.assertNotIn(self.operator, handler.get_queryset(request))

    def test_view_only_operator_cannot_run_kakao_unlink_action(self):
        sync_operator_roles(using="default")
        viewer = get_user_model().objects.create_user(
            username="viewer-operator", is_staff=True
        )
        viewer.groups.add(Group.objects.get(name=OPERATIONS_VIEWER))
        identity = KakaoIdentity.objects.create(
            user=self.creator_user,
            subject_hash="a" * 64,
        )
        request = self.request()
        request.user = viewer
        handler = KakaoIdentityAdmin(KakaoIdentity, AdminSite())
        self.assertTrue(handler.has_view_permission(request, identity))
        self.assertFalse(handler.has_change_permission(request, identity))

    def test_non_superuser_cannot_operate_on_another_staff_account(self):
        operator = get_user_model().objects.create_user(
            username="limited-operator", is_staff=True
        )
        target = get_user_model().objects.create_user(
            username="other-operator", is_staff=True
        )
        identity = KakaoIdentity.objects.create(user=target, subject_hash="b" * 64)
        request = self.request({"confirm_action": "manual_unlink"})
        request.user = operator

        member_admin = MemberAdmin(get_user_model(), AdminSite())
        self.assertFalse(member_admin.can_run_member_action(request, target))

        KakaoIdentityAdmin(KakaoIdentity, AdminSite()).manual_unlink(
            request, KakaoIdentity.objects.filter(pk=identity.pk)
        )
        identity.refresh_from_db()
        self.assertTrue(identity.linked)


class OperatorRoleTests(TestCase):
    def test_standard_roles_are_idempotent_and_never_receive_model_delete(self):
        sync_operator_roles(using="default")
        sync_operator_roles(using="default")
        manager = Group.objects.get(name=OPERATIONS_MANAGER)
        viewer = Group.objects.get(name=OPERATIONS_VIEWER)
        self.assertTrue(manager.permissions.filter(codename="change_campaign").exists())
        self.assertTrue(manager.permissions.filter(codename="change_user").exists())
        self.assertFalse(manager.permissions.filter(codename__startswith="delete_").exists())
        self.assertTrue(viewer.permissions.filter(codename="view_campaign").exists())
        self.assertTrue(viewer.permissions.filter(codename="view_user").exists())
        self.assertFalse(viewer.permissions.exclude(codename__startswith="view_").exists())

    def test_viewer_can_open_objects_but_cannot_post_changes(self):
        sync_operator_roles(using="default")
        viewer = get_user_model().objects.create_user(
            username="read-only-operator", password="test-password", is_staff=True
        )
        viewer.groups.add(Group.objects.get(name=OPERATIONS_VIEWER))
        business_user = get_user_model().objects.create_user(username="viewer-test-business")
        business = BusinessAccount.objects.create(
            user=business_user,
            name="조회 전용 테스트 광고주",
            status=BusinessAccount.Status.WAITLIST,
        )
        campaign = Campaign.objects.create(
            business=business,
            title="조회 전용 테스트 캠페인",
            brand="테스트",
            objective="테스트",
            audience="테스트",
            budget_min=1,
            budget_max=1,
            schedule="협의",
            deliverables="영상",
            rights="없음",
        )
        client = Client()
        client.force_login(viewer)
        change_url = reverse("admin:matching_campaign_change", args=[campaign.pk])

        self.assertEqual(client.get(reverse("admin:index")).status_code, 200)
        service_models = [
            model
            for model in apps.get_models()
            if model._meta.app_label in {"accounts", "creators", "matching"} and model._meta.label != "matching.Block"
        ]
        for model in service_models:
            with self.subTest(model=model._meta.label):
                self.assertEqual(
                    client.get(
                        reverse(
                            f"admin:{model._meta.app_label}_{model._meta.model_name}_changelist"
                        )
                    ).status_code,
                    200,
                )
        self.assertEqual(client.get(change_url).status_code, 200)
        self.assertEqual(client.post(change_url, {}).status_code, 403)


class OperationsDashboardTests(AdminFixtureMixin, TestCase):
    def test_dashboard_surfaces_work_queues_and_all_admin_areas(self):
        self.business.status = BusinessAccount.Status.WAITLIST
        self.business.save(update_fields=["status"])
        self.campaign.status = Campaign.Status.RECEIVED
        self.campaign.operator = None
        self.campaign.next_update_at = timezone.now() - timedelta(hours=1)
        self.campaign.save(update_fields=["status", "operator", "next_update_at"])
        Notification.objects.create(
            user=self.business_user,
            surface="business",
            text="실패 알림",
            email_status="FAILED",
        )
        OperatorAlert.objects.create(
            event_key="dashboard-slack-failure",
            thread_key=f"business:{self.business.pk}",
            kind=OperatorAlert.Kind.BUSINESS_WAITLIST,
            business=self.business,
            occurred_at=timezone.now(),
            status=OperatorAlert.Status.FAILED,
            last_error_code="missing_scope",
        )
        client = Client()
        client.force_login(self.operator)
        response = client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "오늘의 운영 현황")
        self.assertContains(response, "광고주 상담 대기")
        self.assertContains(response, "안내 시점 경과")
        self.assertContains(response, "유튜브 채널·수집")
        counts = {item["label"]: item["count"] for item in response.context["operations_queues"]}
        self.assertEqual(counts["광고주 상담 대기"], 1)
        self.assertEqual(counts["안내 시점 경과"], 1)
        self.assertEqual(counts["담당자 미배정"], 1)
        self.assertEqual(counts["알림 발송 실패"], 1)
        self.assertEqual(counts["Slack 운영 알림 실패"], 1)

        dashboard_links = [
            item["url"]
            for section in ("operations_queues", "operations_summaries")
            for item in response.context[section]
        ]
        for url in dashboard_links:
            with self.subTest(url=url):
                self.assertEqual(client.get(url).status_code, 200)

        self.channel.status = Channel.Status.PAUSED
        self.channel.save(update_fields=["status"])
        response = client.get(reverse("admin:index"))
        counts = {item["label"]: item["count"] for item in response.context["operations_queues"]}
        self.assertEqual(counts["재연결 필요 채널"], 1)

    def test_global_search_returns_cross_model_results(self):
        client = Client()
        client.force_login(self.operator)
        response = client.get(reverse("admin:operations_search"), {"q": "운영 테스트"})
        self.assertEqual(response.status_code, 200)
        kinds = {item["kind"] for item in response.context["results"]}
        self.assertTrue({"광고주", "매칭 요청", "유튜브 채널"}.issubset(kinds))


class CreatorOperationsTests(AdminFixtureMixin, TestCase):
    def grant(self):
        grant = OAuthGrant.objects.create(
            user=self.creator_user,
            subject="subject",
            scopes=["scope"],
            access_encrypted="encrypted-access",
            refresh_encrypted="encrypted-refresh",
            expires_at=timezone.now() + timedelta(hours=1),
        )
        self.channel.grant = grant
        self.channel.save(update_fields=["grant"])
        return grant

    def test_channel_sync_and_failure_retry_actions_enqueue_once(self):
        self.grant()
        channel_admin = ChannelAdmin(Channel, AdminSite())
        channel_admin.enqueue_sync(self.request(), Channel.objects.filter(pk=self.channel.pk))
        first = SyncJob.objects.get(channel=self.channel)
        self.assertEqual(first.status, SyncJob.Status.PENDING)
        first.status = SyncJob.Status.FAILED
        first.finished_at = timezone.now()
        first.save(update_fields=["status", "finished_at"])
        SyncJobAdmin(SyncJob, AdminSite()).retry_jobs(
            self.request(), SyncJob.objects.filter(pk=first.pk)
        )
        self.assertEqual(SyncJob.objects.filter(channel=self.channel).count(), 2)
        self.assertTrue(OperationLog.objects.filter(action__contains="동기화 재시도").exists())

    def test_disconnect_requires_confirmation_and_preserves_channel_shell(self):
        grant = self.grant()
        Video.objects.create(
            channel=self.channel,
            youtube_id="video-id",
            fetched_at=timezone.now(),
        )
        MetricSnapshot.objects.create(
            channel=self.channel,
            report="daily",
            period=28,
            payload={},
            collected_at=timezone.now(),
        )
        handler = ChannelAdmin(Channel, AdminSite())
        response = handler.disconnect_channels(
            self.request(), Channel.objects.filter(pk=self.channel.pk)
        )
        self.assertEqual(response.template_name, "admin/confirm_action.html")
        self.channel.refresh_from_db()
        self.assertEqual(self.channel.status, Channel.Status.CONNECTED)

        handler.disconnect_channels(
            self.request({"confirm_action": "disconnect_channels"}),
            Channel.objects.filter(pk=self.channel.pk),
        )
        self.channel.refresh_from_db()
        grant.refresh_from_db()
        self.assertEqual(self.channel.status, Channel.Status.PAUSED)
        self.assertIsNone(self.channel.grant_id)
        self.assertEqual(self.channel.videos.count(), 0)
        self.assertEqual(self.channel.snapshots.count(), 0)
        self.assertTrue(grant.revoke_pending)


class CollaborationOperationsTests(AdminFixtureMixin, TestCase):
    def test_offer_dispatch_and_withdrawal_require_confirmation(self):
        self.offer.status = MatchOffer.Status.DRAFT
        self.offer.save(update_fields=["status"])
        handler = OfferAdmin(MatchOffer, AdminSite())
        queryset = MatchOffer.objects.filter(pk=self.offer.pk)

        send_response = handler.send_offer(self.request(), queryset)
        withdraw_response = handler.withdraw_offer(self.request(), queryset)

        self.assertEqual(send_response.template_name, "admin/confirm_action.html")
        self.assertEqual(withdraw_response.template_name, "admin/confirm_action.html")
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, MatchOffer.Status.DRAFT)

    def test_operator_can_create_immutable_brief_through_domain_service(self):
        obj = Brief(
            offer=self.offer,
            key_points="핵심 포인트",
            required="광고 표기",
        )
        form = SimpleNamespace(
            cleaned_data={
                "key_points": "핵심 포인트",
                "required": "광고 표기",
                "forbidden": "",
                "notes": "",
            }
        )
        BriefAdmin(Brief, AdminSite()).save_model(self.request(), obj, form, False)
        self.assertIsNotNone(obj.pk)
        self.assertEqual(obj.version, 1)
        self.assertEqual(obj.created_by, self.operator)
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.progress, MatchOffer.Progress.BRIEF)
        self.assertTrue(Message.objects.filter(offer=self.offer, kind=Message.Kind.CARD).exists())

    def test_operator_can_review_submission_and_verify_publication(self):
        brief = Brief.objects.create(
            offer=self.offer,
            version=1,
            key_points="가이드",
            created_by=self.business_user,
            created_by_side="business",
            acknowledged_by=self.creator_user,
            acknowledged_at=timezone.now(),
        )
        self.assertIsNotNone(brief.pk)
        submission = Submission.objects.create(
            offer=self.offer,
            kind=Submission.Kind.DRAFT,
            version=1,
            url="https://youtube.com/watch?v=abcdefghijk",
            submitted_by=self.creator_user,
        )
        SubmissionAdmin(Submission, AdminSite()).save_model(
            self.request(),
            submission,
            SimpleNamespace(cleaned_data={"decision": "approve", "operator_note": "확인 완료"}),
            True,
        )
        submission.refresh_from_db()
        self.offer.refresh_from_db()
        self.assertEqual(submission.status, Submission.Status.APPROVED)
        self.assertEqual(submission.reviewed_by, self.operator)
        self.assertEqual(self.offer.progress, MatchOffer.Progress.SCHEDULED)

        publication = Publication.objects.create(
            offer=self.offer,
            url="https://youtube.com/watch?v=abcdefghijk",
            video_id="abcdefghijk",
            reported_by=self.creator_user,
            published_at=timezone.now(),
        )
        self.offer.progress = MatchOffer.Progress.LIVE
        self.offer.save(update_fields=["progress"])
        PublicationAdmin(Publication, AdminSite()).save_model(
            self.request(),
            publication,
            SimpleNamespace(
                cleaned_data={
                    "check_paid_promotion": True,
                    "check_description_tag": True,
                    "check_pinned_comment": False,
                    "check_link_works": True,
                }
            ),
            True,
        )
        publication.refresh_from_db()
        self.assertEqual(publication.confirmed_by, self.operator)
        self.assertTrue(publication.checks["link_works"])

    def test_operator_can_report_and_confirm_settlement(self):
        self.offer.progress = MatchOffer.Progress.LIVE
        self.offer.save(update_fields=["progress"])
        Publication.objects.create(
            offer=self.offer,
            url="https://youtube.com/watch?v=abcdefghijk",
            video_id="abcdefghijk",
            reported_by=self.creator_user,
            confirmed_by=self.operator,
            confirmed_at=timezone.now(),
        )
        handler = SettlementAdmin(Settlement, AdminSite())
        settlement = Settlement(offer=self.offer)
        handler.save_model(
            self.request(),
            settlement,
            SimpleNamespace(
                cleaned_data={
                    "operation": "report",
                    "operator_amount": 1_200_000,
                    "operator_note": "외부 지급 확인",
                }
            ),
            False,
        )
        settlement.refresh_from_db()
        self.assertEqual(settlement.status, Settlement.Status.PAID)
        self.assertEqual(settlement.amount, 1_200_000)

        handler.save_model(
            self.request(),
            settlement,
            SimpleNamespace(cleaned_data={"operation": "confirm"}),
            True,
        )
        settlement.refresh_from_db()
        self.offer.refresh_from_db()
        self.campaign.refresh_from_db()
        self.assertEqual(settlement.status, Settlement.Status.CONFIRMED)
        self.assertEqual(self.offer.progress, MatchOffer.Progress.SETTLED)
        self.assertEqual(self.campaign.status, Campaign.Status.COMPLETED)

    def test_failed_notification_can_be_requeued(self):
        item = Notification.objects.create(
            user=self.business_user,
            surface="business",
            text="재시도 알림",
            email_status="FAILED",
            email_attempts=5,
        )
        NotificationAdmin(Notification, AdminSite()).retry_failed_email(
            self.request(), Notification.objects.filter(pk=item.pk)
        )
        item.refresh_from_db()
        self.assertEqual(item.email_status, "PENDING")
        self.assertEqual(item.email_attempts, 0)
        self.assertIsNotNone(item.next_email_at)

    def test_failed_slack_alert_can_be_requeued(self):
        item = OperatorAlert.objects.create(
            event_key="retry-slack-alert",
            thread_key=f"business:{self.business.pk}",
            kind=OperatorAlert.Kind.BUSINESS_WAITLIST,
            business=self.business,
            occurred_at=timezone.now(),
            status=OperatorAlert.Status.FAILED,
            attempts=5,
            last_error_code="missing_scope",
        )
        OperatorAlertAdmin(OperatorAlert, AdminSite()).retry_failed(
            self.request(), OperatorAlert.objects.filter(pk=item.pk)
        )
        item.refresh_from_db()
        self.assertEqual(item.status, OperatorAlert.Status.PENDING)
        self.assertEqual(item.attempts, 0)
        self.assertEqual(item.last_error_code, "")
        self.assertIsNotNone(item.next_attempt_at)

    def test_staff_can_download_room_file_without_inline_binary_exposure(self):
        item = RoomFile.objects.create(
            offer=self.offer,
            uploader=self.creator_user,
            filename="evidence.pdf",
            content_type="application/pdf",
            content=b"%PDF-synthetic",
            size=14,
        )
        client = Client()
        client.force_login(self.operator)
        response = client.get(reverse("admin:matching_roomfile_download", args=[item.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"%PDF-synthetic")
        self.assertIn("attachment", response.headers["Content-Disposition"])
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
