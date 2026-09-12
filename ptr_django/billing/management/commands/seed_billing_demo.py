from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.test import override_settings

from accounts.models import AdvertiserAccount
from seed_enrollment.services.contracts import create_order, create_quote
from seed_preparation.models import SeedPreparation


class Command(BaseCommand):
    help = "DEBUG 환경에 Seed 테스트 결제 주문을 만듭니다."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("테스트 결제 데모는 DEBUG=True에서만 만들 수 있습니다.")
        call_command("seed_preparation_demo", stdout=self.stdout)
        advertiser = AdvertiserAccount.objects.get(owner_user__username="seed-preparation-demo")
        advertiser.seed_billing_enabled = True
        advertiser.save(update_fields=["seed_billing_enabled"])
        preparation = advertiser.seed_preparations.get(status=SeedPreparation.Status.PREPARED)
        existing = preparation.seed_orders.filter(intake_lock_active=True).first()
        if existing:
            self.stdout.write(self.style.SUCCESS(f"기존 테스트 주문 사용 · order={existing.id}"))
            return
        with override_settings(BILLING_MODE="test", BILLING_PROVIDER="fake"):
            quote, _ = create_quote(advertiser, preparation.id, preparation.current_batch_id)
            order, _ = create_order(
                advertiser,
                advertiser.owner_user,
                {
                    "quote_id": quote.id,
                    "quote_hash": quote.hash,
                    "preparation_version": quote.preparation_version,
                    "notice_version": "seed-enrollment-test-2026-09.v1",
                    "confirmations": {
                        "facts": True,
                        "rights": True,
                        "amount_and_cancel": True,
                        "future_visibility": True,
                        "test_only": True,
                    },
                },
            )
        self.stdout.write(self.style.SUCCESS(f"테스트 결제 주문 생성 완료 · order={order.id}"))
        self.stdout.write("서버 화면 확인 시 BILLING_MODE=test, BILLING_PROVIDER=fake를 설정하세요.")
