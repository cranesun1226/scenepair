from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import (
    BACKEND_SESSION_KEY,
    HASH_SESSION_KEY,
    SESSION_KEY,
    get_user_model,
)
from django.contrib.sessions.backends.db import SessionStore
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.models import (
    AccountProfile,
    AdvertiserAccount,
    ConsentAcceptance,
    ConsentDocument,
)
from growth.models import Experiment, Product, Visit
from meta_ads.models import (
    ExperimentMetaBinding,
    ExperimentVisitDaily,
    MetaAdAccount,
    MetaCampaign,
    MetaCampaignDaily,
    MetaConnection,
    MetaSyncCoverage,
)


class Command(BaseCommand):
    help = "DEBUG 환경에 Meta 대시보드 화면 검증용 데이터와 세션을 만듭니다."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Meta 데모 데이터는 DEBUG=True에서만 만들 수 있습니다.")
        user, _ = get_user_model().objects.get_or_create(username="meta-dashboard-demo")
        user.is_active = True
        user.save(update_fields=["is_active"])
        profile, _ = AccountProfile.objects.update_or_create(
            user=user,
            defaults={
                "status": AccountProfile.Status.ACTIVE,
                "display_name": "데모 광고주",
                "signup_completed_at": timezone.now(),
            },
        )
        advertiser, _ = AdvertiserAccount.objects.get_or_create(owner_user=user)
        for document in ConsentDocument.objects.all():
            ConsentAcceptance.objects.get_or_create(
                user=user,
                document=document,
                defaults={"source": ConsentAcceptance.Source.SIGNUP},
            )
        product, _ = Product.objects.update_or_create(
            advertiser=advertiser,
            url="https://example.com/running-mate",
            defaults={
                "receipt_enabled": False,
                "name": "러닝메이트",
                "tagline": "작은 팀의 실행을 돕는 협업 도구",
                "category": "생산성",
                "target_roles": ["founder", "team"],
                "needs": ["productivity"],
                "status": Product.Status.SELECTED,
                "public_note": "Meta 성과 대시보드 화면 검증용 제품입니다.",
            },
        )
        experiment, _ = Experiment.objects.update_or_create(
            slug="meta-dashboard-demo",
            defaults={
                "product": product,
                "name": "신규 고객 탐색",
                "status": Experiment.Status.RUNNING,
                "hypothesis": "신규 창업자에게 제품 가치를 알리면 제품 이동이 늘어난다.",
                "budget": 500000,
                "spend": 320000,
                "reported_conversions": 12,
                "report_as_of": timezone.localdate() - timedelta(days=1),
                "conversion_definition": "데모 가입 완료 수동 집계",
                "target_cost_per_outbound": 2000,
                "public_summary": "링크 클릭은 이어지고 있지만 질문 완료 전 이탈이 있어 첫 질문의 설명과 모바일 화면을 함께 점검하고 있어요.",
            },
        )
        connection, _ = MetaConnection.objects.update_or_create(
            advertiser=advertiser,
            defaults={
                "status": MetaConnection.Status.CONNECTED,
                "subject_hmac": "d" * 64,
                "granted_scopes": ["ads_read"],
                "last_validated_at": timezone.now(),
            },
        )
        account, _ = MetaAdAccount.objects.update_or_create(
            connection=connection,
            defaults={
                "external_id": "900000004821",
                "name": "포투런 광고 계정",
                "currency": "KRW",
                "timezone_name": "Asia/Seoul",
                "account_status": "1",
                "last_success_at": timezone.now(),
            },
        )
        campaign, _ = MetaCampaign.objects.update_or_create(
            external_id="900000007310",
            defaults={
                "ad_account": account,
                "name": "신규 고객 탐색",
                "objective": "OUTCOME_TRAFFIC",
                "effective_status": "ACTIVE",
                "last_seen_at": timezone.now(),
            },
        )
        until = timezone.localdate() - timedelta(days=1)
        since = until - timedelta(days=13)
        binding, _ = ExperimentMetaBinding.objects.update_or_create(
            experiment=experiment,
            defaults={
                "campaign": campaign,
                "measurement_status": ExperimentMetaBinding.MeasurementStatus.VERIFIED,
                "comparable_from": since,
                "verified_at": timezone.now() - timedelta(days=14),
            },
        )
        spend = [6000, 7000, 7000, 8000, 8000, 9000, 10000, 8000, 9000, 10000, 12000, 11000, 14000, 6000]
        visits = [18, 19, 19, 20, 21, 22, 23, 22, 21, 22, 21, 22, 21, 21]
        for offset in range(14):
            day = since + timedelta(days=offset)
            revision = binding.id
            MetaCampaignDaily.objects.update_or_create(
                campaign=campaign,
                date=day,
                defaults={
                    "spend": Decimal(spend[offset]),
                    "impressions": 1150 + offset * 40,
                    "link_clicks": 20 + offset,
                    "field_availability": {"inline_link_clicks": True},
                    "fetched_at": timezone.now(),
                    "revision": revision,
                },
            )
            MetaSyncCoverage.objects.update_or_create(
                campaign=campaign,
                date=day,
                defaults={"fetched_at": timezone.now(), "revision": revision},
            )
            visit_count = visits[offset]
            questionnaire_count = 15 if offset < 7 else [18, 17, 18, 17, 18, 17, 15][offset - 7]
            match_count = 12 if offset < 7 else [14, 13, 14, 13, 14, 13, 9][offset - 7]
            outbound_count = 3 if offset < 7 else [5, 4, 4, 4, 5, 4, 4][offset - 7]
            ExperimentVisitDaily.objects.update_or_create(
                experiment=experiment,
                date=day,
                traffic_source=Visit.TrafficSource.META_LINK,
                defaults={
                    "visits": visit_count,
                    "questionnaires": questionnaire_count,
                    "matches": match_count,
                    "outbound_visits": outbound_count,
                    "is_final": day < until,
                    "computed_at": timezone.now(),
                },
            )
        session = SessionStore()
        session[SESSION_KEY] = str(user.pk)
        session[BACKEND_SESSION_KEY] = settings.AUTHENTICATION_BACKENDS[0]
        session[HASH_SESSION_KEY] = user.get_session_auth_hash()
        session["auth_version"] = profile.auth_version
        session["authenticated_at"] = timezone.now().isoformat()
        session["last_seen_at"] = timezone.now().isoformat()
        session.set_expiry(60 * 60 * 8)
        session.save()
        self.stdout.write(self.style.SUCCESS(f"Meta 데모 생성 완료 · experiment={experiment.id}"))
        self.stdout.write(f"{settings.SESSION_COOKIE_NAME}={session.session_key}")
