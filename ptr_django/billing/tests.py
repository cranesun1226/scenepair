import base64
import uuid
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import close_old_connections, connection, transaction
from django.http import QueryDict
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from compliance.test_factories import member, purchase_payload, share, verified
from creators.models import Channel, CreatorProfile, DiscoveryAudience, DiscoveryMetric
from matching.models import BusinessAccount, CollaborationPrice, CollaborationProfile
from matching.paid_discovery import representative_prices

from .errors import BillingError
from .models import ChannelAccess, CreditEntry, PaymentOrder, Refund, Wallet
from .services import apply_payment, confirm_order, create_order, finish_refund, reserve_refund
from .unlocks import confirm_quote, make_quote

# 정상 구매자 조건을 갖춘 기존 금융 회귀 검사. 실제 서비스에 우회 플래그를 두지 않는다.
_create_order, _confirm_quote = create_order, confirm_quote


def create_order(business, data):
    return _create_order(business, {"purchase": purchase_payload(), **data})


def confirm_quote(business, user, quote_id):
    return _confirm_quote(business, user, quote_id, {"purchase": purchase_payload()})


SETTINGS = {
    "ADVERTISER_MONETIZATION_ENABLED": True,
    "ADVERTISER_AUDIENCE_ENABLED": True,
    "PAYMENTS_WRITE_ENABLED": True,
    "TOSS_MODE": "test",
    "TOSS_CLIENT_KEY": "test_ck_synthetic",
    "TOSS_SECRET_KEY": "test_sk_synthetic",
    "PAYMENT_TOKEN_ENCRYPTION_KEY": base64.urlsafe_b64encode(b"test" * 8).decode(),
}


@transaction.atomic
def setup_account(test):
    User = get_user_model()
    test.user = User.objects.create_user(username="credit-brand")
    test.creator = User.objects.create_user(username="credit-creator")
    test.business = BusinessAccount.objects.create(
        user=test.user,
        name="크레딧 광고주",
        website="https://credits.example.com",
        status="REVIEW_APPROVED",
        consented_at=timezone.now(),
    )
    verified(test.business)
    member(test.creator)
    CreatorProfile.objects.create(user=test.creator, consented_at=timezone.now())
    test.wallet = Wallet.objects.create(business=test.business)
    test.channel = make_channel(test.creator, "첫 채널")
    test.client = Client(HTTP_HOST="localhost:3200")
    test.client.force_login(test.user)
    test.client.cookies["porturun_business_session"] = test.client.cookies[
        "porturun_influencer_session"
    ].value


def make_channel(creator, title, fee=100000, views=10000):
    now = timezone.now()
    channel = Channel.objects.create(
        user=creator,
        youtube_id=uuid.uuid4().hex,
        status="CONNECTED",
        metadata={"title": title, "subscriber_count": "10000"},
        data_generation=0,
        next_sync_at=now + timedelta(days=1),
    )
    profile = CollaborationProfile.objects.create(
        channel=channel,
        consented_at=now,
        onboarded_at=now,
        analytics_consent_version="discovery-v2",
        analytics_consented_at=now,
    )
    CollaborationPrice.objects.create(profile=profile, ppl_type="PLANNED", amount=fee)
    metric = DiscoveryMetric.objects.create(
        channel=channel,
        content_type="VIDEO_ON_DEMAND",
        view_sum=views * 2,
        sample_count=2,
        generation=0,
        collected_at=now,
        audience_at=now,
        audience_available=True,
    )
    cells = [
        ("age18-24", "female", 10),
        ("age18-24", "male", 20),
        ("age25-34", "female", 30),
        ("age25-34", "male", 40),
    ]
    cells += [
        (age, gender, 0)
        for age in ("age35-44", "age45-54", "age55-64", "age65-")
        for gender in ("female", "male")
    ]
    DiscoveryAudience.objects.bulk_create(
        [
            DiscoveryAudience(metric=metric, age_group=age, gender=gender, percentage=pct)
            for age, gender, pct in cells
        ]
    )
    share(channel)
    return channel


def payment(order, canceled=0):
    return {
        "orderId": str(order.pk),
        "paymentKey": "synthetic-" + str(order.pk),
        "totalAmount": order.amount,
        "currency": "KRW",
        "method": "카드",
        "status": "CANCELED"
        if canceled == order.amount
        else "PARTIAL_CANCELED"
        if canceled
        else "DONE",
        "cancels": [{"cancelAmount": canceled, "cancelStatus": "DONE"}] if canceled else [],
    }


def fund(test, qty):
    order = create_order(test.business, {"quantity": qty, "client_key": str(uuid.uuid4())})
    return apply_payment(order.pk, payment(order))


def quote(test, mode="single", **extra):
    return make_quote(
        test.business,
        test.user,
        {
            "client_key": str(uuid.uuid4()),
            "mode": mode,
            "channel_ids": [str(test.channel.pk)],
            "filters": {},
            **extra,
        },
    )


@override_settings(**SETTINGS)
class BillingTests(TestCase):
    def setUp(self):
        setup_account(self)

    def test_approval_once_amount_owner_and_done(self):
        order = fund(self, 10)
        apply_payment(order.pk, payment(order))
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.balance, 10)
        self.assertEqual(CreditEntry.objects.filter(kind="TOPUP").count(), 1)
        with self.assertRaises(ValidationError):
            confirm_order(self.business, order.pk, payment(order)["paymentKey"], 100)
        bad = create_order(self.business, {"quantity": 1, "client_key": str(uuid.uuid4())})
        data = payment(bad)
        data["status"] = "IN_PROGRESS"
        apply_payment(bad.pk, data)
        self.assertFalse(CreditEntry.objects.filter(order=bad).exists())
        stranger = get_user_model().objects.create_user(username="stranger")
        other = BusinessAccount.objects.create(user=stranger)
        with self.assertRaises(PaymentOrder.DoesNotExist):
            confirm_order(other, order.pk, payment(order)["paymentKey"], order.amount)

    def test_access_expiry_no_extension_fifo_and_insufficient_atomic(self):
        first, second = fund(self, 1), fund(self, 10)
        q = quote(self)
        result = confirm_quote(self.business, self.user, q.pk)
        self.assertEqual(result["charged_credits"], 1)
        self.assertEqual(confirm_quote(self.business, self.user, q.pk), result)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.remaining, second.remaining), (0, 10))
        expiry = ChannelAccess.objects.get(channel=self.channel).expires_at
        self.assertEqual(
            confirm_quote(self.business, self.user, quote(self).pk)["charged_credits"], 0
        )
        self.assertEqual(ChannelAccess.objects.get(channel=self.channel).expires_at, expiry)
        ChannelAccess.objects.filter(channel=self.channel).update(expires_at=timezone.now())
        self.assertEqual(
            confirm_quote(self.business, self.user, quote(self).pk)["charged_credits"], 1
        )
        other = make_channel(self.creator, "다른 채널")
        Wallet.objects.filter(pk=self.wallet.pk).update(balance=0)
        q = quote(self, mode="selected", channel_ids=[str(other.pk)])
        with self.assertRaises(BillingError):
            confirm_quote(self.business, self.user, q.pk)
        self.assertFalse(ChannelAccess.objects.filter(channel=other).exists())

    def test_quote_changes_expiry_and_bulk_exclusions_no_backfill(self):
        fund(self, 20)
        q = quote(self)
        CollaborationPrice.objects.filter(profile__channel=self.channel).update(amount=90000)
        retried = make_quote(
            self.business,
            self.user,
            {
                "client_key": str(q.client_key),
                "mode": "single",
                "channel_ids": [str(self.channel.pk)],
                "filters": {},
            },
        )
        self.assertEqual(retried.pk, q.pk)
        self.assertEqual(retried.selection, q.selection)
        with self.assertRaises(BillingError) as cm:
            confirm_quote(self.business, self.user, q.pk)
        self.assertEqual(cm.exception.code, "QUOTE_CHANGED")
        stale = make_channel(self.creator, "미집계")
        stale.discovery_metrics.update(collected_at=timezone.now() - timedelta(days=31))
        q = quote(self, mode="all")
        self.assertEqual(len(q.selection), 2)
        self.assertEqual(sum(r["eligible"] for r in q.selection), 1)
        single = quote(self, channel_ids=[str(stale.pk)])
        self.assertEqual(single.required_credits, 1)
        single.expires_at = timezone.now()
        single.save()
        with self.assertRaises(BillingError) as cm:
            confirm_quote(self.business, self.user, single.pk)
        self.assertEqual(cm.exception.code, "QUOTE_EXPIRED")

    def test_refund_holds_unused_credits_then_finishes_once(self):
        order = fund(self, 10)
        confirm_quote(self.business, self.user, quote(self).pk)
        refund = reserve_refund(
            self.business, order.pk, {"quantity": 4, "client_key": str(uuid.uuid4())}
        )
        self.wallet.refresh_from_db()
        self.assertEqual((self.wallet.balance, self.wallet.reserved), (5, 4))
        finish_refund(refund.pk, payment(order, 4000))
        finish_refund(refund.pk, payment(order, 4000))
        self.wallet.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(
            (self.wallet.balance, self.wallet.reserved, order.remaining, order.refunded_amount),
            (5, 0, 5, 4000),
        )
        with self.assertRaises(BillingError):
            reserve_refund(
                self.business, order.pk, {"quantity": 6, "client_key": str(uuid.uuid4())}
            )

    def test_external_cancel_freezes_wallet_and_unknown_refund_keeps_hold(self):
        order = fund(self, 10)
        refund = reserve_refund(
            self.business, order.pk, {"quantity": 4, "client_key": str(uuid.uuid4())}
        )
        finish_refund(refund.pk, payment(order))
        refund.refresh_from_db()
        self.assertEqual(refund.status, Refund.Status.PENDING)
        apply_payment(order.pk, payment(order, 2000))
        self.wallet.refresh_from_db()
        self.assertTrue(self.wallet.review_required)
        self.assertEqual(self.wallet.reserved, 4)

    def test_order_recovery_after_approval_before_topup(self):
        order = create_order(self.business, {"quantity": 2, "client_key": str(uuid.uuid4())})
        from . import toss

        with (
            patch(
                "billing.toss.confirm", side_effect=toss.ProviderFailure("PROVIDER_TIMEOUT", True)
            ),
            patch("billing.toss.lookup", return_value=payment(order)),
        ):
            result = confirm_order(self.business, order.pk, payment(order)["paymentKey"], 2000)
        self.assertEqual(result.status, "PAID")
        self.assertEqual(CreditEntry.objects.get(order=order).delta, 2)

    def test_ledger_immutable_in_orm_and_postgresql(self):
        order = fund(self, 1)
        with self.assertRaises(ValidationError):
            CreditEntry.objects.filter(order=order).update(delta=2)
        if connection.vendor == "postgresql":
            from django.db import DatabaseError, transaction

            with (
                self.assertRaises(DatabaseError),
                transaction.atomic(),
                connection.cursor() as cursor,
            ):
                cursor.execute("UPDATE billing_creditentry SET delta=2")

    def test_identical_search_before_after_and_expired_final_mask(self):
        make_channel(self.creator, "좋은 채널", views=20000)
        fund(self, 10)
        url = "/api/business/creator-channels/?age=age18-24&age=age25-34&gender=female&ordering=target_cpv_asc"
        before = self.client.get(url)
        self.assertEqual(before.status_code, 200, before.content)
        before = before.json()
        self.assertTrue(
            all(row["cpv"] is None and row["target_share"] is None for row in before["creators"])
        )
        confirm_quote(self.business, self.user, quote(self).pk)
        after = self.client.get(url).json()
        ChannelAccess.objects.filter(channel=self.channel).update(expires_at=timezone.now())
        expired = self.client.get(url).json()

        def key(data):
            return data["total"], [row["channel_id"] for row in data["creators"]]

        self.assertEqual(key(before), key(after))
        self.assertEqual(key(after), key(expired))
        self.assertEqual(
            next(row for row in after["creators"] if row["channel_id"] == str(self.channel.pk))[
                "target_share"
            ],
            40,
        )
        for route in ["creators/", "creator-channels/", f"creators/{self.channel.pk}/"]:
            response = self.client.get("/api/business/" + route).json()
            row = response.get("creator", response.get("creators", [{}])[0])
            self.assertIsNone(row["avg_views"])
            self.assertFalse(row.get("reports"))

    def test_same_price_row_ranges_representative_zero_missing_and_invalid(self):
        CollaborationPrice.objects.create(
            profile=self.channel.collaboration, ppl_type="SHORTS", amount=50000
        )
        DiscoveryMetric.objects.create(
            channel=self.channel,
            content_type="SHORTS",
            view_sum=1000,
            sample_count=1,
            generation=0,
            collected_at=timezone.now(),
        )

        def query(raw):
            return list(representative_prices(self.user, QueryDict(raw))[0])

        self.assertEqual(query("fee_max=60000&cpv_max=20"), [])
        self.assertEqual(query("ordering=cpv_asc")[0].ppl_type, "PLANNED")
        self.assertEqual(query("ordering=cpv_desc")[0].ppl_type, "SHORTS")
        gender = query("gender=female")[0]
        self.assertEqual(gender._target_share, 40)
        self.assertEqual(gender._target_cpv, 25)
        zero = query("age=age65-")[0]
        self.assertEqual(zero._target_share, 0)
        self.assertIsNone(zero._target_cpv)
        self.assertEqual(len(query("subscriber_min=10000&subscriber_max=10000")), 1)
        for raw in [
            "cpv_min=20&cpv_max=10",
            "cpv_min=NaN",
            "target_cpv_max=100",
            "age=invalid",
            "fee_min=-1",
        ]:
            with self.assertRaises(ValidationError):
                query(raw)
        self.channel.discovery_metrics.update(audience_available=False)
        self.assertIsNone(query("gender=female")[0]._target_share)


@override_settings(**SETTINGS)
class BillingConcurrencyTests(TransactionTestCase):
    def setUp(self):
        setup_account(self)

    def parallel(self, fn):
        def work():
            close_old_connections()
            try:
                return fn()
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(lambda _: work(), range(2)))

    def test_concurrent_approvals_and_bulk_unlock_charge_once(self):
        if connection.vendor != "postgresql":
            self.skipTest("실제 행 잠금은 PostgreSQL에서 검증한다.")
        order = create_order(self.business, {"quantity": 10, "client_key": str(uuid.uuid4())})
        self.parallel(lambda: apply_payment(order.pk, payment(order)))
        quotes = [quote(self, mode="all"), quote(self, mode="all")]

        def unlock():
            q = quotes.pop()
            return confirm_quote(self.business, self.user, q.pk)

        results = self.parallel(unlock)
        self.assertEqual(sum(r["charged_credits"] for r in results), 1)
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.balance, 9)
        self.assertEqual(ChannelAccess.objects.count(), 1)

    def test_order_creation_waits_for_withdrawal_and_rechecks_active_owner(self):
        from threading import Event

        from accounts.services import withdraw_user

        if connection.vendor != "postgresql":
            self.skipTest("실제 행 잠금은 PostgreSQL에서 검증한다.")
        started = Event()

        def create_after_authentication():
            close_old_connections()
            try:
                started.set()
                create_order(self.business, {"quantity": 1, "client_key": str(uuid.uuid4())})
                return "created"
            except ValidationError:
                return "blocked"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                get_user_model().objects.select_for_update().get(pk=self.user.pk)
                future = pool.submit(create_after_authentication)
                self.assertTrue(started.wait(timeout=5))
                with self.assertRaises(FutureTimeout):
                    future.result(timeout=0.2)
                withdraw_user(self.user.pk)
            self.assertEqual(future.result(timeout=5), "blocked")
        self.assertFalse(PaymentOrder.objects.exists())

    def test_refund_and_spend_compete_without_negative_balance(self):
        if connection.vendor != "postgresql":
            self.skipTest("실제 행 잠금은 PostgreSQL에서 검증한다.")
        order = fund(self, 1)
        q = quote(self)

        def spend():
            try:
                confirm_quote(self.business, self.user, q.pk)
                return "spend"
            except BillingError:
                return "blocked"

        def refund():
            try:
                reserve_refund(
                    self.business, order.pk, {"quantity": 1, "client_key": str(uuid.uuid4())}
                )
                return "refund"
            except BillingError:
                return "blocked"

        def run(fn):
            close_old_connections()
            try:
                return fn()
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, [spend, refund]))
        self.assertEqual(results.count("blocked"), 1)
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.balance, 0)
