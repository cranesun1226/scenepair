"""외부 연결·DB 없이 검수 근거의 표시와 원문 만료 경계를 확인한다."""

from datetime import timedelta
from datetime import timezone as datetime_timezone

from django.contrib.admin.sites import AdminSite
from django.test import SimpleTestCase
from django.utils import timezone

from matching.models import AdvertisingCandidate

from .admin import BrandSuggestionAdmin
from .models import BrandSuggestion, VideoSnapshot


class ReviewEvidenceDisplayTests(SimpleTestCase):
    def setUp(self):
        self.admin = BrandSuggestionAdmin(BrandSuggestion, AdminSite())
        self.candidate = AdvertisingCandidate(video_id="ABCDEFGHIJK")
        self.suggestion = BrandSuggestion(
            candidate=self.candidate,
            revision=7,
            proposed={"evidence": {"source_field": "description", "offset": 152}},
        )
        now = timezone.now()
        self.snapshot = VideoSnapshot(
            candidate=self.candidate,
            fetched_at=now,
            expires_at=now + timedelta(days=30),
            paid_promotion=True,
            payload={"description": "원문 고지"},
        )

    def test_source_location_and_review_version_are_readable(self):
        for field, label in (("title", "영상 제목"), ("description", "영상 설명")):
            with self.subTest(field=field):
                self.suggestion.proposed["evidence"]["source_field"] = field
                html = self.admin.video_details(self.suggestion)
                self.assertIn(str(self.candidate.pk), html)
                self.assertIn(str(self.suggestion.pk), html)
                self.assertIn("검수 버전: 7", html)
                self.assertIn("영상 ID: ABCDEFGHIJK", html)
                self.assertIn(f"자동 고지 근거: {label} · 문자 위치(0부터): 152", html)
                self.assertIn("영상 재생 시각과 다릅니다", html)
                self.assertIn(self.snapshot.expires_at.isoformat(), html)

    def test_absent_or_unknown_api_label_is_not_a_negative_ad_verdict(self):
        for value, label in ((False, "표시 없음"), (None, "미확인")):
            with self.subTest(value=value):
                self.snapshot.paid_promotion = value
                html = self.admin.video_details(self.suggestion)
                self.assertIn(f"API 유료 프로모션 표시: {label}", html)
                self.assertIn("유료 광고가 아니라는 뜻이 아닙니다", html)

    def test_expired_source_is_not_rendered_but_identity_remains(self):
        self.snapshot.expires_at = timezone.now() - timedelta(seconds=1)
        self.suggestion.proposed["evidence"]["excerpt"] = "만료된 자동 근거"
        html = self.admin.video_details(self.suggestion)
        self.assertIn("영상 원문 갱신 필요", html)
        self.assertIn(str(self.candidate.pk), html)
        self.assertIn("검수 버전: 7", html)
        self.assertIn(self.snapshot.expires_at.isoformat(), html)
        self.assertNotIn("원문 고지", html)
        self.assertNotIn("만료된 자동 근거", html)

    def test_external_content_is_escaped_and_unknown_source_is_not_inferred(self):
        self.suggestion.proposed["evidence"] = {
            "source_field": "<script>unknown</script>",
            "excerpt": "<script>excerpt</script>",
        }
        self.snapshot.payload = {
            "description": '<img src=x onerror="alert(1)">',
            "discovery_details": ["<script>route</script>"],
        }
        html = self.admin.video_details(self.suggestion)
        self.assertIn("출처 미확인 · 문자 위치(0부터): 미확인", html)
        self.assertIn("&lt;script&gt;excerpt&lt;/script&gt;", html)
        self.assertNotIn("<script>", html)
        self.assertNotIn("<img", html)

    def test_missing_snapshot_keeps_identity_without_fetching(self):
        self.candidate._state.fields_cache["research_snapshot"] = None
        html = self.admin.video_details(self.suggestion)
        self.assertIn(str(self.candidate.pk), html)
        self.assertIn("영상 원문 갱신 필요", html)

    def test_timezone_offset_and_zero_position_are_preserved(self):
        self.snapshot.fetched_at = self.snapshot.fetched_at.astimezone(
            datetime_timezone(timedelta(hours=9))
        )
        self.suggestion.proposed["evidence"]["offset"] = 0
        html = self.admin.video_details(self.suggestion)
        self.assertIn(self.snapshot.fetched_at.isoformat(), html)
        self.assertIn("+09:00", html)
        self.assertIn("문자 위치(0부터): 0", html)

    def test_no_object_or_candidate_is_safe(self):
        self.assertEqual(self.admin.video_details(None), "—")
        self.assertEqual(self.admin.video_details(BrandSuggestion()), "—")
