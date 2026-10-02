"""저장값을 바꾸지 않는 분류와 지원 일정 선택성의 회귀 검사."""

from datetime import timedelta
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase
from django.utils import timezone

from .collaboration_state import history_label, is_closed_offer, offer_group
from .discovery import is_open_offer
from .models import MatchOffer
from .views import clean_application_pitch
from .workspace import offer_next_action


class CollaborationStateTests(SimpleTestCase):
    def test_all_internal_steps_preserve_contract_classification(self):
        for status, _ in MatchOffer.Status.choices:
            for progress, _ in MatchOffer.Progress.choices:
                offer = MatchOffer(status=status, progress=progress)
                expected = (
                    "history"
                    if progress == "SETTLED" or status in {"DECLINED", "WITHDRAWN", "EXPIRED"}
                    else "active"
                    if status == "CONFIRMED"
                    else "before"
                )
                with self.subTest(status=status, progress=progress):
                    self.assertEqual(offer_group(offer), expected)
                    self.assertEqual(is_open_offer(offer), expected != "history")
                    self.assertEqual(offer.status, status)
                    self.assertEqual(offer.progress, progress)

    def test_expiry_boundary_and_closed_confirmation_are_history(self):
        now = timezone.now()
        for status in ("APPLIED", "SENT", "COUNTER", "INTERESTED"):
            for delta, expected in ((-1, "history"), (0, "history"), (1, "before")):
                offer = MatchOffer(status=status, expires_at=now + timedelta(seconds=delta))
                self.assertEqual(offer_group(offer, now), expected)
        self.assertEqual(offer_group(MatchOffer(status="CONFIRMED", expires_at=now), now), "active")
        self.assertEqual(offer_group(MatchOffer(status="CONFIRMED", closed_at=now), now), "history")

    def test_history_does_not_call_rejected_or_cancelled_work_complete(self):
        for status, progress, label in (
            ("DECLINED", "NONE", "거절"),
            ("WITHDRAWN", "NONE", "제안 종료"),
            ("EXPIRED", "NONE", "응답 기한 만료"),
            ("SENT", "NONE", "응답 기한 만료"),
            ("CONFIRMED", "LIVE", "중단"),
            ("CONFIRMED", "SETTLED", "완료"),
        ):
            self.assertEqual(history_label(MatchOffer(status=status, progress=progress)), label)

    def test_terminal_legacy_rows_need_no_backfill_to_hide_next_actions(self):
        for offer in (
            MatchOffer(status="DECLINED"),
            MatchOffer(status="CONFIRMED", progress="SETTLED"),
        ):
            self.assertTrue(is_closed_offer(offer))
            self.assertEqual(offer_next_action(offer, "creator")["actor"], "none")

    def test_availability_is_optional_and_bounded(self):
        data = {
            "creator_fee": 700000,
            "ppl_type": "SIMPLE",
            "idea": "테스트 아이디어",
            "shared_fields": [],
        }
        for value in (None, "", "   ", "다음 달"):
            result = clean_application_pitch({**data, "available_schedule": value})
            self.assertEqual(result[3], (value or "").strip())
        self.assertEqual(clean_application_pitch(data)[3], "")
        with self.assertRaises(ValidationError):
            clean_application_pitch({**data, "available_schedule": "x" * 301})
        for change in (
            {"creator_fee": 0},
            {"idea": ""},
            {"ppl_type": "OTHER"},
            {"shared_fields": ["secret"]},
        ):
            with self.assertRaises(ValidationError):
                clean_application_pitch({**data, **change})

    def test_clock_is_shared_at_exact_expiry(self):
        now = timezone.now()
        offer = MatchOffer(status="SENT", expires_at=now)
        with patch("matching.collaboration_state.timezone.now", return_value=now):
            self.assertEqual(offer_group(offer), "history")
