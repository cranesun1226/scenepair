from django.test import SimpleTestCase

from billing.services.providers import TossProvider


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
                        "canceledAt": "2026-09-12T10:05:00+09:00",
                    }
                ],
            }
        )

        self.assertEqual(result.method, "CARD")
        self.assertEqual(result.cancels[0].transaction_id, "test-cancel-key")
        self.assertEqual(result.cancels[0].amount, 20_000)
        self.assertIsNotNone(result.cancels[0].canceled_at.tzinfo)
