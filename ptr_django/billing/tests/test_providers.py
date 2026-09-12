from django.test import SimpleTestCase

from billing.services.providers import ProviderError, TossProvider


class TossProviderContractTests(SimpleTestCase):
    def test_card_method_and_cancels_are_normalized_from_payment_response(self):
        result = TossProvider()._normalize(
            {
                "status": "CANCELED",
                "paymentKey": "test-payment-key",
                "orderId": "test-order-id",
                "totalAmount": 20_000,
                "currency": "KRW",
                "method": "카드",
                "mId": "test-mid",
                "approvedAt": "2026-09-12T10:00:00+09:00",
                "cancels": [
                    {
                        "transactionKey": "test-cancel-key",
                        "cancelAmount": 20_000,
                        "cancelStatus": "DONE",
                        "canceledAt": "2026-09-12T10:05:00+09:00",
                    }
                ],
            }
        )

        self.assertEqual(result.method, "CARD")
        self.assertEqual(result.cancels[0].transaction_id, "test-cancel-key")
        self.assertEqual(result.cancels[0].amount, 20_000)
        self.assertIsNotNone(result.cancels[0].canceled_at.tzinfo)

    def test_pending_cancel_is_not_normalized_as_settled_money(self):
        result = TossProvider()._normalize({
            "totalAmount": 20_000,
            "cancels": [{"transactionKey": "pending-cancel", "cancelAmount": 20_000,
                         "canceledAt": "2026-09-12T10:05:00+09:00", "cancelStatus": "IN_PROGRESS"}],
        })
        self.assertEqual(result.cancels, ())

    def test_noninteger_provider_amount_is_rejected(self):
        for amount in (True, 1.5, "20000", -1):
            with self.subTest(amount=amount), self.assertRaises(ProviderError):
                TossProvider()._normalize({"totalAmount": amount})
