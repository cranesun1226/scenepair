from django.test import SimpleTestCase

from .video_identity import canonical_video_id, public_video_url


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
