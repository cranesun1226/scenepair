"""로컬 전용 역할별 QA 계정과 협업 시나리오를 다시 만든다."""

import os
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import WithdrawalRecord
from accounts.operator_roles import OPERATIONS_MANAGER, OPERATIONS_VIEWER, sync_operator_roles
from creators.models import Channel, CreatorProfile, MetricSnapshot, Video
from matching.audience import CONSENT_VERSION, replace_audience_slices
from matching.constants import PPL_TYPE_ORDER
from matching.directory_services import transition_entries
from matching.models import (
    Brief,
    BusinessAccount,
    Campaign,
    CampaignMessage,
    CollaborationPrice,
    CollaborationProfile,
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    ContactPreference,
    InquiryThread,
    MatchOffer,
    Message,
    Notification,
    OperationLog,
    Publication,
    QuickPhrase,
    Report,
    ReviewComment,
    RoomFile,
    SchedulePlan,
    Settlement,
    Submission,
)

USERS = {
    "creator": "qa-local-creator-main",
    "creator_empty": "qa-local-creator-empty",
    "creator_onboarding_chrome": "qa-local-creator-onboarding-chrome",
    "creator_onboarding_webkit": "qa-local-creator-onboarding-webkit",
    "business": "qa-local-business-main",
    "business_pending": "qa-local-business-pending",
    "operator": "qa-local-operator-manager",
    "viewer": "qa-local-operator-viewer",
}


class Command(BaseCommand):
    help = "DEBUG 로컬 DB에 재사용 가능한 QA 계정과 역할별 시나리오를 준비합니다."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("로컬 QA 시드는 DEBUG 환경에서만 실행할 수 있습니다.")
        password = os.environ.get("QA_ACCOUNT_PASSWORD", "")
        if not password or len(password) < 12:
            raise CommandError("QA_ACCOUNT_PASSWORD 환경 변수에 12자 이상 비밀번호를 설정하세요.")
        existing = get_user_model().objects.filter(username__in=USERS.values())
        for user in existing:
            withdrawn = user.email == "" and WithdrawalRecord.objects.filter(user=user).exists()
            if (user.email != f"{user.username}@example.test" and not withdrawn) or user.is_superuser:
                raise CommandError(f"기존 사용자 {user.username}의 소유권을 확인할 수 없습니다.")

        with transaction.atomic():
            users = self._users(password)
            now = timezone.now()
            self._clear(users)
            business = self._business(users["business"], "QA 승인 광고주", True, now)
            self._business(users["business_pending"], "QA 심사 대기 광고주", False, now)
            channel = self._creator(users["creator"], now)
            CreatorProfile.objects.create(user=users["creator_empty"], consented_at=now)
            for role in ("creator_onboarding_chrome", "creator_onboarding_webkit"):
                user = users[role]
                CreatorProfile.objects.create(user=user, consented_at=now)
                onboarding_channel = Channel.objects.create(
                    user=user, youtube_id=f"{user.username}-channel",
                    metadata={"title": "QA 가입 조건 등록 채널"},
                    status=Channel.Status.CONNECTED, metadata_at=now,
                    last_synced_at=now, next_sync_at=now + timedelta(days=30),
                )
                CollaborationProfile.objects.create(channel=onboarding_channel)
            self._scenarios(business, channel, users, now)
            entry = CompanyDirectoryEntry.objects.create(name="QA 조사 브랜드", website="https://example.test/researched-brand", description="공개 광고 이력을 확인한 테스트 브랜드", created_by=users["operator"], updated_by=users["operator"])
            CompanyAdvertisingEvidence.objects.create(entry=entry, source="YOUTUBE", url="https://www.youtube.com/watch?v=qa-example", checked_on=now.date(), internal_note="QA 비공개 조사 메모")
            transition_entries(users["operator"], CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish")

        self.stdout.write(self.style.SUCCESS(f"로컬 QA 계정 {len(USERS)}개와 시나리오를 준비했습니다."))
        for role, username in USERS.items():
            self.stdout.write(f"{role}: {username}")
        self.stdout.write(
            "비밀번호는 출력하지 않습니다. 저장소 루트의 .qa-password에서 확인하세요."
        )

    def _users(self, password):
        sync_operator_roles()
        result = {}
        for role, username in USERS.items():
            user, _ = get_user_model().objects.get_or_create(
                username=username, defaults={"email": f"{username}@example.test"}
            )
            user.email = f"{username}@example.test"
            user.is_active = True
            user.is_staff = role in {"operator", "viewer"}
            user.is_superuser = False
            user.set_password(password)
            user.save()
            user.groups.clear()
            user.user_permissions.clear()
            if role in {"operator", "viewer"}:
                group_name = OPERATIONS_MANAGER if role == "operator" else OPERATIONS_VIEWER
                user.groups.add(Group.objects.get(name=group_name))
            result[role] = user
        return result

    def _clear(self, users):
        # QA 소유 데이터만 초기화한다. 일반 로컬 데이터에는 손대지 않는다.
        business_users = [users["business"], users["business_pending"]]
        creator_users = [user for role, user in users.items() if role.startswith("creator")]
        # QA 운영 계정으로 만든 기업과 감사 기록만 초기화한다.
        entries = CompanyDirectoryEntry.objects.filter(created_by__in=[users["operator"], users["viewer"]])
        OperationLog.objects.filter(directory_entry__in=entries).delete()
        entries.delete()
        InquiryThread.objects.filter(business__user__in=business_users).delete()
        InquiryThread.objects.filter(channel__user__in=creator_users).delete()
        Campaign.objects.filter(business__user__in=business_users).delete()
        Channel.objects.filter(user__in=creator_users).delete()
        BusinessAccount.objects.filter(user__in=business_users).delete()
        CreatorProfile.objects.filter(user__in=creator_users).delete()
        ContactPreference.objects.filter(user__in=users.values()).delete()
        Notification.objects.filter(user__in=users.values()).delete()
        QuickPhrase.objects.filter(user__in=users.values()).delete()
        Report.objects.filter(reporter__in=users.values()).delete()
        WithdrawalRecord.objects.filter(user__in=users.values()).delete()

    def _business(self, user, name, approved, now):
        email = user.email
        business = BusinessAccount.objects.create(
            user=user,
            name=name,
            website="https://example.test/qa",
            representative="QA 담당자",
            login_email=email,
            contact_email=email,
            contact_phone="01000000000",
            status=(BusinessAccount.Status.REVIEW_APPROVED if approved else BusinessAccount.Status.WAITLIST),
            consented_at=now,
            started_at=now if approved else None,
            waitlist_requested_at=None if approved else now,
            review_note="로컬 QA 시나리오",
        )
        ContactPreference.objects.create(user=user, email=email, email_verified=True)
        return business

    def _creator(self, user, now):
        CreatorProfile.objects.create(user=user, consented_at=now)
        ContactPreference.objects.create(user=user, email=user.email, email_verified=True)
        channel = Channel.objects.create(
            user=user,
            youtube_id="qa-local-channel-main",
            metadata={
                "title": "QA 라이프 채널",
                "description": "로컬 QA를 위한 가상 채널",
                "country": "KR",
                "subscriber_count": "42000",
                "video_count": "24",
                "view_count": "1800000",
            },
            status=Channel.Status.CONNECTED,
            avg_views=18500,
            avg_views_at=now,
            metadata_at=now,
            last_synced_at=now,
            next_sync_at=now + timedelta(days=30),
        )
        profile = CollaborationProfile.objects.create(
            channel=channel, available=True, consented_at=now, onboarded_at=now,
            analytics_consent_version=CONSENT_VERSION, analytics_consented_at=now,
        )
        for index, ppl_type in enumerate(PPL_TYPE_ORDER):
            CollaborationPrice.objects.create(
                profile=profile, ppl_type=ppl_type, amount=(index + 3) * 200000
            )
        for index in range(3):
            Video.objects.create(
                channel=channel,
                youtube_id=f"qa-local-video-{index + 1}",
                metadata={
                    "title": f"QA 영상 {index + 1}",
                    "published_at": (now - timedelta(days=index + 2)).isoformat(),
                    "view_count": str(12000 + index * 5000),
                    "like_count": str(350 + index * 100),
                    "comment_count": str(20 + index * 10),
                },
                fetched_at=now,
            )
        report_rows = {
            "summary": [{"engagedViews": 41000, "views": 52000, "estimatedMinutesWatched": 245000,
                         "averageViewDuration": 283, "averageViewPercentage": 46,
                         "subscribersGained": 380, "subscribersLost": 25, "likes": 2100,
                         "comments": 180, "shares": 110}],
            "daily": [{"day": (now.date() - timedelta(days=day)).isoformat(),
                       "engagedViews": 1300 + day * 50, "views": 1700 + day * 60,
                       "estimatedMinutesWatched": 8000 + day * 200} for day in (2, 1, 0)],
            "top_videos": [{"video": "qa-local-video-1", "engagedViews": 18000,
                            "views": 22000, "estimatedMinutesWatched": 90000}],
            "content": [{"creatorContentType": "VIDEO_ON_DEMAND", "engagedViews": 35000,
                         "views": 44000, "averageViewDuration": 283}],
            "demographics": [{"ageGroup": "age25-34", "gender": "female", "viewerPercentage": 34.5},
                             {"ageGroup": "age35-44", "gender": "male", "viewerPercentage": 20.1}],
            "countries": [{"country": "KR", "engagedViews": 39000, "views": 49000}],
            "devices": [{"deviceType": "MOBILE", "engagedViews": 30000, "views": 38000}],
            "traffic": [{"insightTrafficSourceType": "YT_SEARCH", "engagedViews": 14000,
                         "views": 17000}],
        }
        for period in (28, 90, 365):
            for report, rows in report_rows.items():
                MetricSnapshot.objects.create(
                    channel=channel, report=report, period=period,
                    payload={"status": "AVAILABLE", "rows": rows,
                             "requested_start": (now.date() - timedelta(days=period)).isoformat(),
                             "requested_end": now.date().isoformat(),
                             "actual_start": (now.date() - timedelta(days=period)).isoformat(),
                             "actual_end": now.date().isoformat()},
                    collected_at=now,
                )
        replace_audience_slices(channel.pk, {"status": "AVAILABLE", "rows": report_rows["demographics"]}, now)
        return channel

    def _campaign(self, business, title, mode, status, now, **extra):
        return Campaign.objects.create(
            business=business,
            title=title,
            mode=mode,
            status=status,
            published_at=now if mode == Campaign.Mode.DIRECT and status == Campaign.Status.RECEIVED else None,
            desired_ppl_type="PLANNED",
            brand="QA 테스트 브랜드",
            product_url="https://example.test/product",
            objective="브랜드·제품 인지도",
            audience="20~40대 라이프스타일 관심 시청자",
            budget_min=700000,
            budget_max=1500000,
            schedule="협의",
            deliverables="유튜브 영상 1건",
            rights="2차 활용: 별도 협의 · 경쟁사 제한: 없음",
            **extra,
        )

    def _offer(self, campaign, channel, status, source, now, progress="NONE"):
        return MatchOffer.objects.create(
            campaign=campaign,
            channel=channel,
            status=status,
            source=source,
            proposed_fee_min=800000,
            proposed_fee_max=800000,
            creator_fee=800000,
            ppl_type="PLANNED",
            idea="QA 제품 사용기를 자연스럽게 소개합니다.",
            available_schedule="협의",
            shared_fields=["summary", "audience"],
            share_consented_at=now if status in {"APPLIED", "INTERESTED", "COUNTER", "SELECTED", "CONFIRMED"} else None,
            final_terms="기획 PPL 영상 1건, 보수 800,000원",
            terms_version=1 if status == "CONFIRMED" else 0,
            business_approved_version=1 if status == "CONFIRMED" else 0,
            creator_approved_version=1 if status == "CONFIRMED" else 0,
            confirmed_at=now if status == "CONFIRMED" else None,
            progress=progress,
            expires_at=now + timedelta(days=14),
        )

    def _scenarios(self, business, channel, users, now):
        direct = Campaign.Mode.DIRECT
        operator = Campaign.Mode.OPERATOR
        business_user, creator_user, manager = (
            users["business"], users["creator"], users["operator"]
        )
        self._campaign(business, "QA 공개 모집 · 지원 시작", direct, "RECEIVED", now)
        self._campaign(business, "QA 광고주 초안 · 편집", direct, "DRAFT", now)
        consultation = self._campaign(
            business, "QA 운영 의뢰 · 상담", operator, "NEEDS_INFO", now, operator=manager
        )
        CampaignMessage.objects.create(
            campaign=consultation, author=manager, side="operator", text="목표 시청자를 확인해 주세요."
        )

        cases = [
            ("첫 대화 대기", direct, "RECEIVED", "APPLIED", "CREATOR_APPLIED", "NONE"),
            ("광고주 직접 제안 · 인플루언서 응답", direct, "NEGOTIATING", "SENT", "BUSINESS_SOURCED", "NONE"),
            ("인플루언서 지원 · 광고주 검토", direct, "RECEIVED", "APPLIED", "CREATOR_APPLIED", "NONE"),
            ("인플루언서 의향 확인 · 광고주 선정", direct, "PROPOSED", "INTERESTED", "BUSINESS_SOURCED", "NONE"),
            ("조건 변경 요청 · 광고주 검토", direct, "NEGOTIATING", "COUNTER", "BUSINESS_SOURCED", "NONE"),
            ("조건 협의 · 양측 승인", direct, "NEGOTIATING", "SELECTED", "BUSINESS_SOURCED", "NONE"),
            ("운영 섭외 초안", operator, "SOURCING", "DRAFT", "OPERATOR_SOURCED", "NONE"),
            ("거절된 제안 · 이력", direct, "CLOSED", "DECLINED", "BUSINESS_SOURCED", "NONE"),
            ("응답 기한 만료 · 이력", direct, "CLOSED", "EXPIRED", "BUSINESS_SOURCED", "NONE"),
            ("철회된 제안 · 이력", direct, "CLOSED", "WITHDRAWN", "CREATOR_APPLIED", "NONE"),
            ("가이드 전달 · 인플루언서 확인", operator, "AGREED", "CONFIRMED", "OPERATOR_SOURCED", "BRIEF"),
            ("기획안 제출 · 광고주 검수", direct, "AGREED", "CONFIRMED", "BUSINESS_SOURCED", "REVIEW"),
            ("초안 수정 · 의견 반영", direct, "AGREED", "CONFIRMED", "BUSINESS_SOURCED", "PRODUCTION"),
            ("영상 공개 예정", direct, "AGREED", "CONFIRMED", "BUSINESS_SOURCED", "SCHEDULED"),
            ("공개 확인 · 지급 보고", direct, "AGREED", "CONFIRMED", "BUSINESS_SOURCED", "LIVE"),
            ("정산 완료 · 이력", direct, "COMPLETED", "CONFIRMED", "BUSINESS_SOURCED", "SETTLED"),
        ]
        report_offer = None
        for title, mode, campaign_status, offer_status, source, progress in cases:
            campaign = self._campaign(
                business, f"QA {title}", mode, campaign_status, now,
                operator=manager if mode == operator else None,
            )
            offer = self._offer(campaign, channel, offer_status, source, now, progress)
            if title == "첫 대화 대기":
                continue
            message = Message.objects.create(
                offer=offer, author=business_user, side="business", text="QA 협업을 시작합니다."
            )
            if progress == "BRIEF":
                content = b"Local QA reference file\n"
                RoomFile.objects.create(
                    offer=offer, uploader=business_user, filename="qa-guide.txt",
                    content_type="text/plain", content=content, size=len(content), message=message,
                )
            if progress == "SETTLED":
                report_offer = offer
            if offer_status != "CONFIRMED":
                continue
            SchedulePlan.objects.create(
                offer=offer, version=1,
                brief_due_at=now + timedelta(days=2),
                plan_due_at=now + timedelta(days=5),
                draft_due_at=now + timedelta(days=10),
                publication_due_at=now + timedelta(days=20),
                settlement_due_at=now + timedelta(days=30),
                proposed_by=manager,
                business_approved_at=now,
                creator_approved_at=now,
            )
            if progress in {"BRIEF", "REVIEW", "PRODUCTION", "SCHEDULED", "LIVE", "SETTLED"}:
                Brief.objects.create(
                    offer=offer, version=1, key_points="제품 사용 경험",
                    required="유료 광고 표기", forbidden="효능 단정 표현",
                    created_by=business_user, created_by_side="business",
                    acknowledged_by=creator_user if progress != "BRIEF" else None,
                    acknowledged_at=now if progress != "BRIEF" else None,
                )
            if progress in {"REVIEW", "PRODUCTION", "SCHEDULED", "LIVE", "SETTLED"}:
                plan = Submission.objects.create(
                    offer=offer, kind="PLAN", version=1,
                    url="https://example.test/qa-plan", note="QA 기획안",
                    status="SUBMITTED" if progress == "REVIEW" else "APPROVED",
                    submitted_by=creator_user,
                    reviewed_by=business_user if progress != "REVIEW" else None,
                    reviewed_at=now if progress != "REVIEW" else None,
                )
                if progress == "PRODUCTION":
                    ReviewComment.objects.create(
                        submission=plan, author=business_user, side="business",
                        kind="SUGGESTION", text="인트로를 짧게 구성해 주세요."
                    )
            if progress in {"SCHEDULED", "LIVE", "SETTLED"}:
                Submission.objects.create(
                    offer=offer, kind="DRAFT", version=1,
                    url="https://example.test/qa-draft", status="APPROVED",
                    submitted_by=creator_user, reviewed_by=business_user, reviewed_at=now,
                )
            if progress in {"LIVE", "SETTLED"}:
                Publication.objects.create(
                    offer=offer, url="https://www.youtube.com/watch?v=qa-local-video-1",
                    video_id="qa-local-video-1", published_at=now,
                    reported_by=creator_user,
                    checks={"paid_promotion": True, "description_tag": True, "link_works": True},
                    confirmed_by=business_user if progress == "SETTLED" else None,
                    confirmed_at=now if progress == "SETTLED" else None,
                )
                Settlement.objects.create(
                    offer=offer, status="CONFIRMED" if progress == "SETTLED" else "PENDING",
                    amount=800000,
                    reported_by=business_user if progress == "SETTLED" else None,
                    reported_at=now if progress == "SETTLED" else None,
                    confirmed_by=creator_user if progress == "SETTLED" else None,
                    confirmed_at=now if progress == "SETTLED" else None,
                )

        pitch = self._campaign(
            business, "QA 역제안 종료 · 다시 제안 가능", direct, "CLOSED", now,
            origin=Campaign.Origin.PITCH,
        )
        self._offer(pitch, channel, "WITHDRAWN", "CREATOR_PITCHED", now)
        Report.objects.create(
            reporter=creator_user, reported_user=business_user,
            offer=report_offer, reason=Report.Reason.SPAM,
            detail="로컬 QA 신고 검토 예시", status=Report.Status.PENDING,
        )

        Notification.objects.create(
            user=creator_user, surface="creator", text="QA 협업 제안이 도착했습니다."
        )
        Notification.objects.create(
            user=business_user, surface="business", text="QA 지원이 접수되었습니다."
        )
        QuickPhrase.objects.create(
            user=creator_user, surface="creator", text="자료 확인 후 답변드리겠습니다."
        )
        QuickPhrase.objects.create(
            user=business_user, surface="business", text="일정을 확인하겠습니다."
        )
