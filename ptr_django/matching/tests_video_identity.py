from django.test import SimpleTestCase, TestCase

from .models import CompanyAdvertisingEvidence, CompanyDirectoryEntry
from .video_identity import (
    YOUTUBE_VIDEO_URL_RE,
    canonical_video_id,
    public_video_q,
    public_video_url,
)


class PublicVideoQueryTests(TestCase):
    def test_generated_identity_tracks_bulk_and_previous_slot_url_changes(self):
        from .ppl import canonical_evidence

        entry = CompanyDirectoryEntry.objects.create(name="합성 파생 ID")
        row = CompanyAdvertisingEvidence.objects.create(
            entry=entry, source="YOUTUBE", url="https://www.youtube.com/watch?v=OLDVIDEO001"
        )
        query = CompanyAdvertisingEvidence.objects.filter(pk=row.pk)
        self.assertTrue(query.values_list("video_identity_current", flat=True).get())
        query.update(url="https://youtu.be/NEWVIDEO001")
        self.assertFalse(query.values_list("video_identity_current", flat=True).get())
        identity = canonical_evidence(query).values_list("_video_id", flat=True).get()
        self.assertEqual(identity, "NEWVIDEO001")
        query.update(url="https://www.youtube.com/watch?v=NEWVIDEO001", video_id="NEWVIDEO001")
        self.assertTrue(query.values_list("video_identity_current", flat=True).get())

    def test_fast_path_keeps_url_policy_for_legacy_and_inconsistent_ids(self):
        entry = CompanyDirectoryEntry.objects.create(name="합성 URL 검사")
        cases = [
            ("https://www.youtube.com/watch?v=AbCdEf_12-3", "AbCdEf_12-3"),
            ("https://www.youtube.com/watch?v=AbCdEf_12-3", ""),
            ("https://www.youtube.com/watch?v=AbCdEf_12-3", "otherID0001"),
            ("https://www.youtube.com/watch?v=short", "short"),
            ("https://www.youtube.com/watch?v=!!!!!!!!!!!", "!!!!!!!!!!!"),
            ("https://www.youtube.com/watch?v=AbCdEf_12-3&feature=shared", "AbCdEf_12-3"),
            ("https://www.youtube.com/watch?feature=shared&v=AbCdEf_12-3", ""),
            ("https://www.youtube.com/watch?v=AbCdEf_12-3#fragment", ""),
            ("https://youtu.be/AbCdEf_12-3?t=20", "AbCdEf_12-3"),
            ("https://m.youtube.com/shorts/AbCdEf_12-3", "AbCdEf_12-3"),
            ("https://music.youtube.com/embed/AbCdEf_12-3", ""),
            ("HTTP://WWW.YOUTUBE.COM/watch?v=AbCdEf_12-3", "AbCdEf_12-3"),
            ("https://youtube.com.evil.example/watch?v=AbCdEf_12-3", "AbCdEf_12-3"),
            ("https://evil.example/AbCdEf_12-3", "AbCdEf_12-3"),
            ("https://www.youtube.com/watch?v=AbCdEf_12-34", "AbCdEf_12-3"),
        ]
        rows = CompanyAdvertisingEvidence.objects.bulk_create(
            [
                CompanyAdvertisingEvidence(
                    entry=entry, source="YOUTUBE", url=url, video_id=video_id
                )
                for url, video_id in cases
            ]
        )
        expected = set(
            CompanyAdvertisingEvidence.objects.filter(url__iregex=YOUTUBE_VIDEO_URL_RE).values_list(
                "pk", flat=True
            )
        )
        actual = set(
            CompanyAdvertisingEvidence.objects.filter(public_video_q()).values_list("pk", flat=True)
        )
        self.assertEqual(actual, expected)
        self.assertIn(rows[0].pk, actual)
        self.assertNotIn(rows[3].pk, actual)
        self.assertEqual(
            set(
                CompanyDirectoryEntry.objects.filter(public_video_q("evidence__")).values_list(
                    "evidence__pk", flat=True
                )
            ),
            expected,
        )


class VideoIdentityTests(SimpleTestCase):
    def test_all_supported_addresses_identify_the_same_video(self):
        for url in (
            "https://www.youtube.com/watch?v=ABCDEFGHIJK&t=30s",
            "https://youtube.com/watch?si=tracked&v=ABCDEFGHIJK#part",
            "https://youtu.be/ABCDEFGHIJK?t=30",
            "https://m.youtube.com/shorts/ABCDEFGHIJK",
            "https://music.youtube.com/live/ABCDEFGHIJK",
            "https://www.youtube.com/embed/ABCDEFGHIJK",
            "https://www.youtube.com/v/ABCDEFGHIJK",
        ):
            with self.subTest(url=url):
                self.assertEqual(canonical_video_id(url), "ABCDEFGHIJK")

    def test_spoof_or_unknown_host_and_bad_ids_are_not_video_identity(self):
        for url in (
            "https://youtube.com.attacker.test/watch?v=ABCDEFGHIJK",
            "https://attacker.test/youtube.com/watch?v=ABCDEFGHIJK",
            "https://user:secret@www.youtube.com/watch?v=ABCDEFGHIJK",
            "javascript:ABCDEFGHIJK",
            "https://youtube.com/watch?v=short",
            "https://youtube.com/channel/ABCDEFGHIJK",
            "https://www.youtube.com/shorts/ABCDEFGHIJK/other",
        ):
            with self.subTest(url=url):
                self.assertIsNone(canonical_video_id(url))

    def test_public_video_links_keep_playback_time_and_drop_other_queries(self):
        self.assertEqual(
            public_video_url("https://youtu.be/ABCDEFGHIJK?t=95s&token=private#note"),
            "https://www.youtube.com/watch?v=ABCDEFGHIJK&t=95s",
        )
        self.assertEqual(
            public_video_url("https://youtube.com/watch?v=ABCDEFGHIJK&t=private&email=secret"),
            "https://www.youtube.com/watch?v=ABCDEFGHIJK",
        )
