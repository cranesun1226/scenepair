"""연락처 없는 JSONL 채널 식별자 목록을 반복 가능하게 등록한다."""

import json
import sys

from django.core.management.base import BaseCommand, CommandError

from automation.channel_candidates import register
from automation.models import YouTubeChannelCandidate


class Command(BaseCommand):
    help = "JSONL의 channel_id, language_hint만 등록합니다."

    def add_arguments(self, parser):
        parser.add_argument("--input", required=True, help="JSONL 경로 또는 - (stdin)")
        parser.add_argument("--source", default="workbook-2026")
        parser.add_argument(
            "--include-known", action="store_true", help="서비스의 기존 유료광고 채널도 등록"
        )

    def handle(self, **options):
        source = options["source"]
        if not source or len(source) > 64:
            raise CommandError("출처 길이를 확인하세요.")
        stream = sys.stdin if options["input"] == "-" else open(options["input"], encoding="utf-8")
        processed, rows = 0, []
        try:
            for line in stream:
                if not line.strip():
                    continue
                row = json.loads(line)
                if not isinstance(row, dict) or set(row) - {"channel_id", "language_hint"}:
                    raise CommandError("채널 ID와 언어 힌트만 허용합니다.")
                rows.append(row)
                if len(rows) == 500:
                    processed += register(rows, source)
                    rows = []
            if rows:
                processed += register(rows, source)
        finally:
            if stream is not sys.stdin:
                stream.close()
        if options["include_known"]:
            from automation.automatic_contract import video_language
            from automation.models import VideoSnapshot

            # 기존 등록분도 동일한 우선순위로 정렬한다. 수집 진행·배정 토큰은 유지한다.
            YouTubeChannelCandidate.objects.filter(language_hint="ko").exclude(priority=1).update(
                priority=1
            )
            rows = []
            for channel, payload in (
                VideoSnapshot.objects.filter(available=True, paid_promotion=True)
                .values_list("channel_id", "payload")
                .iterator(chunk_size=500)
            ):
                if not channel:
                    continue
                rows.append(
                    {
                        "channel_id": channel,
                        "language_hint": "ko"
                        if video_language(payload) == "confirmed"
                        else "unknown",
                    }
                )
                if len(rows) == 500:
                    register(rows, "existing-paid")
                    rows = []
            if rows:
                register(rows, "existing-paid")
        self.stdout.write(
            json.dumps(
                {
                    "processed": processed,
                    "channels": YouTubeChannelCandidate.objects.count(),
                    "korean_hint": YouTubeChannelCandidate.objects.filter(
                        language_hint="ko"
                    ).count(),
                }
            )
        )
