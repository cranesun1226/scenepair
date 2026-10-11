"""로컬 전용 역할별 QA 계정과 협업 시나리오를 다시 만든다."""

import base64
import hashlib
import os
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts.admin_security import encrypt_secret
from accounts.models import AdminCredential, WithdrawalRecord
from accounts.operator_roles import OPERATIONS_MANAGER, OPERATIONS_VIEWER, sync_operator_roles
from automation.models import CollectionJob
from creators.models import (
    Channel,
    CreatorProfile,
    DiscoveryAudience,
    DiscoveryMetric,
    MetricSnapshot,
    Video,
)
from matching.audience import current_consent_version, replace_audience_slices
from matching.constants import PPL_TYPE_ORDER
from matching.directory_services import ensure_business_advertiser, transition_entries
from matching.models import (
    Brief,
    BusinessAccount,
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
    OperatorAlert,
    OutreachRecord,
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
    "creator_onboarding_layout": "qa-local-creator-onboarding-layout",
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
        if settings.TOSS_MODE == "live":
            raise CommandError("실결제 환경에는 합성 사업자·동의 증빙을 만들 수 없습니다.")
        password = os.environ.get("QA_ACCOUNT_PASSWORD", "")
        if not password or len(password) < 12:
            raise CommandError("QA_ACCOUNT_PASSWORD 환경 변수에 12자 이상 비밀번호를 설정하세요.")
        existing = get_user_model().objects.filter(username__in=USERS.values())
        from billing.models import Wallet

        if Wallet.objects.filter(business__user__in=existing).exists():
            raise CommandError(
                "과금 기록이 있는 QA 계정은 다시 시드할 수 없습니다. 별도의 임시 DB를 사용하세요."
            )
        for user in existing:
            withdrawn = user.email == "" and WithdrawalRecord.objects.filter(user=user).exists()
            if (
                user.email != f"{user.username}@example.test" and not withdrawn
            ) or user.is_superuser:
                raise CommandError(f"기존 사용자 {user.username}의 소유권을 확인할 수 없습니다.")

        with transaction.atomic():
            users = self._users(password)
            now = timezone.now()
            self._clear(users)
            business = self._business(users["business"], "QA 승인 광고주", True, now)
            self._business(users["business_pending"], "QA 심사 대기 광고주", False, now)
            channel = self._creator(users["creator"], now)
            from compliance.test_factories import member, share, verified

            for role, user in users.items():
                if role not in {"operator", "viewer"}:
                    member(user)
            verified(business)
            share(channel)
            CreatorProfile.objects.create(user=users["creator_empty"], consented_at=now)
            for role in (
                "creator_onboarding_chrome",
                "creator_onboarding_webkit",
                "creator_onboarding_layout",
            ):
                user = users[role]
                CreatorProfile.objects.create(user=user, consented_at=now)
                onboarding_channel = Channel.objects.create(
                    user=user,
                    youtube_id=f"{user.username}-channel",
                    metadata={"title": "QA 가입 조건 등록 채널"},
                    status=Channel.Status.CONNECTED,
                    metadata_at=now,
                    last_synced_at=now,
                    next_sync_at=now + timedelta(days=30),
                )
                CollaborationProfile.objects.create(channel=onboarding_channel)
            self._scenarios(business, channel, users, now)
            self._ppl_categories(users["operator"], now)
            # 종료된 합성 보강 결과만 준비한다. 작업자가 실행할 대기/활성 작업은 만들지 않는다.
            for status, reason in [
                (CollectionJob.Status.PARTIAL, "budget_exhausted"),
                (CollectionJob.Status.FAILED, "forbidden"),
            ]:
                CollectionJob.objects.update_or_create(
                    requested_by=users["operator"],
                    kind="enrich",
                    options={"qa_fixture": "enrichment-error", "case": reason},
                    defaults={
                        "status": status,
                        "reason": reason,
                        "active_key": None,
                        "stats": {"api_calls": 3, "search_calls": 0, "videos": 1},
                    },
                )
            entry = CompanyDirectoryEntry.objects.create(
                name="QA 조사 브랜드",
                website="https://example.test/researched-brand",
                description="공개 광고 이력을 확인한 테스트 브랜드",
                created_by=users["operator"],
                updated_by=users["operator"],
            )
            from matching.test_factories import directory_logo

            directory_logo(entry)
            CompanyAdvertisingEvidence.objects.create(
                entry=entry,
                source="OTHER",
                url="https://example.test/synthetic-qa-campaign",
                title="QA 제품 사용기",
                channel_name="QA 광고 채널",
                published_on=(now - timedelta(days=30)).date(),
                checked_on=now.date(),
                internal_note="QA 비공개 조사 메모",
            )
            transition_entries(
                users["operator"], CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
            )

        self.stdout.write(
            self.style.SUCCESS(f"로컬 QA 계정 {len(USERS)}개와 시나리오를 준비했습니다.")
        )
        for role, username in USERS.items():
            self.stdout.write(f"{role}: {username}")
        self.stdout.write(
            "비밀번호는 출력하지 않습니다. 실행 환경의 QA_ACCOUNT_PASSWORD를 사용합니다."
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
                credential, _ = AdminCredential.objects.get_or_create(user=user)
                seed = os.environ.get("QA_ADMIN_TOTP_SECRET", "")
                if seed:
                    secret = base64.b32encode(
                        hashlib.sha256((seed + username).encode()).digest()
                    ).decode()
                    credential.secret = encrypt_secret(secret)
                    credential.confirmed_at = timezone.now()
                    credential.last_step = -1
                    credential.version += 1
                    credential.save()
            result[role] = user
        return result

    def _clear(self, users):
        # 명시적인 QA 소유 범위 안에서만 FK 의존 순서대로 초기화한다.
        business_users = [users["business"], users["business_pending"]]
        creator_users = [user for role, user in users.items() if role.startswith("creator")]
        entries = CompanyDirectoryEntry.objects.filter(
            Q(created_by__in=[users["operator"], users["viewer"]])
            | Q(linked_business__user__in=business_users)
        )
        offers = MatchOffer.objects.filter(
            Q(advertiser__in=entries) | Q(channel__user__in=creator_users)
        )
        OutreachRecord.objects.filter(advertiser__in=entries).delete()
        OperationLog.objects.filter(
            Q(directory_entry__in=entries)
            | Q(offer__in=offers)
            | Q(business__user__in=business_users)
        ).delete()
        Report.objects.filter(Q(reporter__in=users.values()) | Q(advertiser__in=entries)).delete()
        InquiryThread.objects.filter(
            Q(advertiser__in=entries) | Q(channel__user__in=creator_users)
        ).delete()
        OperatorAlert.objects.filter(offer__in=offers).delete()
        offers.delete()
        from automation.models import AutomaticBrand, AutomaticEvidence

        AutomaticEvidence.objects.filter(evidence__entry__in=entries).delete()
        AutomaticBrand.objects.filter(company__in=entries).delete()
        entries.delete()
        Channel.objects.filter(user__in=creator_users).delete()
        BusinessAccount.objects.filter(user__in=business_users).delete()
        CreatorProfile.objects.filter(user__in=creator_users).delete()
        ContactPreference.objects.filter(user__in=users.values()).delete()
        Notification.objects.filter(user__in=users.values()).delete()
        QuickPhrase.objects.filter(user__in=users.values()).delete()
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
            status=(
                BusinessAccount.Status.REVIEW_APPROVED
                if approved
                else BusinessAccount.Status.WAITLIST
            ),
            consented_at=now,
            started_at=now if approved else None,
            waitlist_requested_at=None if approved else now,
            review_note="로컬 QA 시나리오",
        )
        from matching.test_factories import business_logo

        business_logo(business)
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
            channel=channel,
            available=True,
            consented_at=now,
            onboarded_at=now,
            analytics_consent_version=current_consent_version(),
            analytics_consented_at=now,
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
            "summary": [
                {
                    "engagedViews": 41000,
                    "views": 52000,
                    "estimatedMinutesWatched": 245000,
                    "averageViewDuration": 283,
                    "averageViewPercentage": 46,
                    "subscribersGained": 380,
                    "subscribersLost": 25,
                    "likes": 2100,
                    "comments": 180,
                    "shares": 110,
                }
            ],
            "daily": [
                {
                    "day": (now.date() - timedelta(days=day)).isoformat(),
                    "engagedViews": 1300 + day * 50,
                    "views": 1700 + day * 60,
                    "estimatedMinutesWatched": 8000 + day * 200,
                }
                for day in (2, 1, 0)
            ],
            "top_videos": [
                {
                    "video": "qa-local-video-1",
                    "engagedViews": 18000,
                    "views": 22000,
                    "estimatedMinutesWatched": 90000,
                }
            ],
            "content": [
                {
                    "creatorContentType": "VIDEO_ON_DEMAND",
                    "engagedViews": 35000,
                    "views": 44000,
                    "averageViewDuration": 283,
                }
            ],
            "demographics": [
                {"ageGroup": "age25-34", "gender": "female", "viewerPercentage": 34.5},
                {"ageGroup": "age35-44", "gender": "male", "viewerPercentage": 20.1},
            ],
            "countries": [{"country": "KR", "engagedViews": 39000, "views": 49000}],
            "devices": [{"deviceType": "MOBILE", "engagedViews": 30000, "views": 38000}],
            "traffic": [
                {"insightTrafficSourceType": "YT_SEARCH", "engagedViews": 14000, "views": 17000}
            ],
        }
        for period in (28, 90, 365):
            for report, rows in report_rows.items():
                MetricSnapshot.objects.create(
                    channel=channel,
                    report=report,
                    period=period,
                    payload={
                        "status": "AVAILABLE",
                        "rows": rows,
                        "requested_start": (now.date() - timedelta(days=period)).isoformat(),
                        "requested_end": now.date().isoformat(),
                        "actual_start": (now.date() - timedelta(days=period)).isoformat(),
                        "actual_end": now.date().isoformat(),
                    },
                    collected_at=now,
                )
        replace_audience_slices(
            channel.pk, {"status": "AVAILABLE", "rows": report_rows["demographics"]}, now
        )
        if settings.ADVERTISER_MONETIZATION_ENABLED:
            # 임시 QA DB용 가상 표본이다. 실제 YouTube 수집 결과로 사용하지 않는다.
            from matching.audience import ADULT_AGES

            for content_type, views in [("SHORTS", 24000), ("VIDEO_ON_DEMAND", 37000)]:
                metric = DiscoveryMetric.objects.create(
                    channel=channel,
                    content_type=content_type,
                    view_sum=views,
                    sample_count=2,
                    generation=channel.data_generation,
                    collected_at=now,
                    audience_at=now,
                    audience_available=True,
                )
                values = {("age25-34", "female"): 34.5, ("age35-44", "male"): 20.1}
                DiscoveryAudience.objects.bulk_create(
                    [
                        DiscoveryAudience(
                            metric=metric,
                            age_group=age,
                            gender=gender,
                            percentage=values.get((age, gender), 0),
                        )
                        for age in ADULT_AGES
                        for gender in ("female", "male")
                    ]
                )
        return channel

    def _offer(self, advertiser, channel, status, source, now, progress="NONE", title="QA 협업"):
        return MatchOffer.objects.create(
            advertiser=advertiser,
            product_name=title,
            product_url="https://example.test/product",
            deliverables="유튜브 영상 1건",
            rights="2차 활용 별도 협의",
            delivery_consented_at=now if source == "CREATOR_PITCHED" else None,
            delivered_at=now,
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
            share_consented_at=now
            if status in {"APPLIED", "INTERESTED", "COUNTER", "SELECTED", "CONFIRMED"}
            else None,
            final_terms="기획 PPL 영상 1건, 보수 800,000원"
            if status in {"SELECTED", "CONFIRMED"}
            else "",
            terms_version=1 if status in {"SELECTED", "CONFIRMED"} else 0,
            business_approved_version=1 if status == "CONFIRMED" else 0,
            creator_approved_version=1 if status == "CONFIRMED" else 0,
            confirmed_at=now if status == "CONFIRMED" else None,
            progress=progress,
            expires_at=now + timedelta(days=14),
        )

    def _scenarios(self, business, channel, users, now):
        advertiser = ensure_business_advertiser(business)
        business_user, creator_user, manager = (
            users["business"],
            users["creator"],
            users["operator"],
        )
        cases = [
            ("첫 대화 대기", "APPLIED", "CREATOR_PITCHED", "NONE"),
            ("광고주 직접 제안 · 인플루언서 응답", "SENT", "BUSINESS_SOURCED", "NONE"),
            ("인플루언서 역제안 · 광고주 검토", "APPLIED", "CREATOR_PITCHED", "NONE"),
            ("인플루언서 의향 확인 · 광고주 선정", "INTERESTED", "BUSINESS_SOURCED", "NONE"),
            ("조건 변경 요청 · 광고주 검토", "COUNTER", "BUSINESS_SOURCED", "NONE"),
            ("조건 협의 · 양측 승인", "SELECTED", "BUSINESS_SOURCED", "NONE"),
            ("운영 섭외 초안", "DRAFT", "OPERATOR_SOURCED", "NONE"),
            ("거절된 제안 · 이력", "DECLINED", "BUSINESS_SOURCED", "NONE"),
            ("응답 기한 만료 · 이력", "EXPIRED", "BUSINESS_SOURCED", "NONE"),
            ("철회된 제안 · 이력", "WITHDRAWN", "CREATOR_PITCHED", "NONE"),
            ("가이드 전달 · 인플루언서 확인", "CONFIRMED", "BUSINESS_SOURCED", "BRIEF"),
            ("기획안 제출 · 광고주 검수", "CONFIRMED", "BUSINESS_SOURCED", "REVIEW"),
            ("초안 수정 · 의견 반영", "CONFIRMED", "BUSINESS_SOURCED", "PRODUCTION"),
            ("영상 공개 예정", "CONFIRMED", "BUSINESS_SOURCED", "SCHEDULED"),
            ("공개 확인 · 지급 보고", "CONFIRMED", "BUSINESS_SOURCED", "LIVE"),
            ("정산 완료 · 이력", "CONFIRMED", "BUSINESS_SOURCED", "SETTLED"),
        ]
        report_offer = None
        for index, (title, offer_status, source, progress) in enumerate(cases):
            selected_channel = channel
            if index:
                selected_channel = Channel.objects.create(
                    user=creator_user,
                    youtube_id=f"qa-collaboration-{index}",
                    metadata={**channel.metadata, "title": f"QA {title}"},
                    status="CONNECTED",
                    next_sync_at=now + timedelta(days=30),
                )
                profile = CollaborationProfile.objects.create(
                    channel=selected_channel, consented_at=now
                )
                for price in channel.collaboration.prices.all():
                    CollaborationPrice.objects.create(
                        profile=profile, ppl_type=price.ppl_type, amount=price.amount
                    )
            offer = self._offer(
                advertiser,
                selected_channel,
                offer_status,
                source,
                now,
                progress,
                title=f"QA {title}",
            )
            if title == "첫 대화 대기":
                continue
            message = Message.objects.create(
                offer=offer, author=business_user, side="business", text="QA 협업을 시작합니다."
            )
            if progress == "BRIEF":
                content = b"Local QA reference file\n"
                RoomFile.objects.create(
                    offer=offer,
                    uploader=business_user,
                    filename="qa-guide.txt",
                    content_type="text/plain",
                    content=content,
                    size=len(content),
                    message=message,
                )
            if progress == "SETTLED":
                report_offer = offer
            if offer_status != "CONFIRMED":
                continue
            SchedulePlan.objects.create(
                offer=offer,
                version=1,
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
                    offer=offer,
                    version=1,
                    key_points="제품 사용 경험",
                    required="유료 광고 표기",
                    forbidden="효능 단정 표현",
                    created_by=business_user,
                    created_by_side="business",
                    acknowledged_by=creator_user if progress != "BRIEF" else None,
                    acknowledged_at=now if progress != "BRIEF" else None,
                )
            if progress in {"REVIEW", "PRODUCTION", "SCHEDULED", "LIVE", "SETTLED"}:
                plan = Submission.objects.create(
                    offer=offer,
                    kind="PLAN",
                    version=1,
                    url="https://example.test/qa-plan",
                    note="QA 기획안",
                    status="SUBMITTED" if progress == "REVIEW" else "APPROVED",
                    submitted_by=creator_user,
                    reviewed_by=business_user if progress != "REVIEW" else None,
                    reviewed_at=now if progress != "REVIEW" else None,
                )
                if progress == "PRODUCTION":
                    ReviewComment.objects.create(
                        submission=plan,
                        author=business_user,
                        side="business",
                        kind="SUGGESTION",
                        text="인트로를 짧게 구성해 주세요.",
                    )
            if progress in {"SCHEDULED", "LIVE", "SETTLED"}:
                Submission.objects.create(
                    offer=offer,
                    kind="DRAFT",
                    version=1,
                    url="https://example.test/qa-draft",
                    status="APPROVED",
                    submitted_by=creator_user,
                    reviewed_by=business_user,
                    reviewed_at=now,
                )
            if progress in {"LIVE", "SETTLED"}:
                Publication.objects.create(
                    offer=offer,
                    url="https://www.youtube.com/watch?v=qa-local-video-1",
                    video_id="qa-local-video-1",
                    published_at=now,
                    reported_by=creator_user,
                    checks={"paid_promotion": True, "description_tag": True, "link_works": True},
                    confirmed_by=business_user if progress == "SETTLED" else None,
                    confirmed_at=now if progress == "SETTLED" else None,
                )
                Settlement.objects.create(
                    offer=offer,
                    status="CONFIRMED" if progress == "SETTLED" else "PENDING",
                    amount=800000,
                    reported_by=business_user if progress == "SETTLED" else None,
                    reported_at=now if progress == "SETTLED" else None,
                    confirmed_by=creator_user if progress == "SETTLED" else None,
                    confirmed_at=now if progress == "SETTLED" else None,
                )

        self._offer(
            advertiser,
            channel,
            "WITHDRAWN",
            "CREATOR_PITCHED",
            now,
            title="QA 역제안 종료 · 다시 제안 가능",
        )
        Report.objects.create(
            reporter=creator_user,
            reported_user=business_user,
            offer=report_offer,
            reason=Report.Reason.SPAM,
            detail="로컬 QA 신고 검토 예시",
            status=Report.Status.PENDING,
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

    def _ppl_categories(self, operator, now):
        from automation.models import AutomaticBrand, AutomaticEvidence, VideoSnapshot
        from automation.youtube_advertiser_contract import VERSION, observed_identity
        from matching.models import AdvertisingCandidate

        for number, (label, product) in enumerate(
            [
                ("뷰티", "QA 선크림"),
                ("보험", "QA 보험 리모델링"),
                ("통신", "QA 여행 eSIM 요금제"),
            ]
        ):
            name = f"QA 분야 {label}"
            channel_id = f"qa-category-{number}"
            identity = observed_identity(name, [], channel_id)
            entry = CompanyDirectoryEntry.objects.create(
                name=name,
                origin="YOUTUBE",
                observed_identity_key=identity,
                logo_required=False,
                created_by=operator,
            )
            candidate, _ = AdvertisingCandidate.objects.get_or_create(
                video_id=f"QA_FIELD00{number}",
                defaults={
                    "url": f"https://www.youtube.com/watch?v=QA_FIELD00{number}",
                    "imported_by": operator,
                },
            )
            if candidate.imported_by_id != operator.pk:
                raise CommandError("분야 검증 후보의 QA 소유권을 확인할 수 없습니다.")
            excerpt = f"{name} 유료광고입니다. {product}를 소개합니다."
            VideoSnapshot.objects.update_or_create(
                candidate=candidate,
                defaults={
                    "channel_id": channel_id,
                    "available": True,
                    "paid_promotion": True,
                    "fetched_at": now,
                    "expires_at": now + timedelta(days=30),
                    "payload": {"description": excerpt},
                },
            )
            evidence = CompanyAdvertisingEvidence.objects.create(
                entry=entry,
                candidate=candidate,
                source="YOUTUBE",
                url=candidate.url,
                title=f"QA 분야 {label} 영상",
                channel_name="QA 분야 검증 채널",
                published_on=now.date(),
                checked_on=now.date(),
            )
            brand = AutomaticBrand.objects.create(
                identity_key=identity,
                brand=name,
                company=entry,
                verified_at=now,
                expires_at=now + timedelta(days=30),
            )
            AutomaticEvidence.objects.create(
                evidence=evidence,
                candidate=candidate,
                brand=brand,
                product=product,
                excerpt=excerpt,
                keywords=[label],
                source_field="description",
                policy_version=VERSION,
                verified_at=now,
                expires_at=now + timedelta(days=30),
            )
            transition_entries(
                operator, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
            )
