"""수집 CSV를 검수 후보로만 가져온다. 외부 호출·기업 자동 공개는 하지 않는다."""

import csv
import io
import re
from datetime import date, datetime

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from compliance.advertiser_policy import advertiser_write, require_advertiser_derivation

from .models import AdvertisingCandidate
from .rooms import youtube_video_id

HEADERS = {
    "video_id": "videoId",
    "url": "영상URL",
    "title": "영상제목",
    "channel_name": "채널명",
    "published_on": "게시일",
    "collected_at": "수집일시",
    "estimated_advertisers": "추정광고주",
    "excerpt": "근거발췌",
}


def preview_csv(content):
    if len(content) > 2 * 1024 * 1024:
        raise ValidationError("CSV는 2MB 이하로 가져와 주세요.")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeError:
        raise ValidationError("UTF-8 CSV 파일을 선택해 주세요.") from None
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or not ({"videoId", "영상URL"} & set(reader.fieldnames)):
        raise ValidationError("영상URL 또는 videoId 열이 필요합니다.")
    rows = []
    try:
        for line, raw in enumerate(reader, 2):
            if len(rows) >= 5000:
                raise ValidationError("한 번에 5,000행까지 가져올 수 있습니다.")
            row = {
                key: str(raw.get(header) or raw.get(key) or "").strip()
                for key, header in HEADERS.items()
            }
            try:
                if not re.fullmatch(r"[A-Za-z0-9_-]{11}", row["video_id"]):
                    row["video_id"] = youtube_video_id(row["url"])
                if not re.fullmatch(r"[A-Za-z0-9_-]{11}", row["video_id"]):
                    raise ValidationError("영상 ID를 확인해 주세요.")
                if row["url"] and youtube_video_id(row["url"]) != row["video_id"]:
                    raise ValidationError("영상 URL과 ID가 일치하지 않습니다.")
                row["url"] = f"https://www.youtube.com/watch?v={row['video_id']}"
                if row["published_on"]:
                    posted = row["published_on"]
                    row["published_on"] = (
                        datetime.fromisoformat(posted.replace("Z", "+00:00")).date()
                        if "T" in posted
                        else date.fromisoformat(posted)
                    ).isoformat()
                if row["collected_at"]:
                    collected = datetime.fromisoformat(row["collected_at"].replace("Z", "+00:00"))
                    if timezone.is_naive(collected):
                        collected = timezone.make_aware(collected)
                    row["collected_at"] = collected.isoformat()
                candidate = candidate_from_row(row)
                candidate.full_clean(validate_unique=False)
                error = ""
            except (ValidationError, ValueError) as exc:
                error = (
                    " ".join(exc.messages)
                    if isinstance(exc, ValidationError)
                    else "날짜 형식을 확인해 주세요."
                )
            rows.append({"line": line, "data": row, "error": error})
    except csv.Error:
        raise ValidationError("CSV 형식을 확인해 주세요.") from None
    existing = set(
        AdvertisingCandidate.objects.filter(
            video_id__in=[row["data"]["video_id"] for row in rows]
        ).values_list("video_id", flat=True)
    )
    seen = set()
    for row in rows:
        key = row["data"]["video_id"]
        row["duplicate"] = key in existing or key in seen
        if not row["error"]:
            seen.add(key)
    return rows


def candidate_from_row(row):
    return AdvertisingCandidate(
        **{
            **row,
            "published_on": row["published_on"] or None,
            "collected_at": row["collected_at"] or None,
        }
    )


@transaction.atomic
@advertiser_write()
def import_rows(actor, rows):
    from .directory_services import require_directory_manager

    require_directory_manager(actor)
    require_advertiser_derivation()
    counts = {"created": 0, "duplicate": 0, "error": 0}
    for row in rows:
        if row["error"]:
            counts["error"] += 1
            continue
        candidate = candidate_from_row(row["data"])
        candidate.full_clean(validate_unique=False)
        _, created = AdvertisingCandidate.objects.get_or_create(
            video_id=candidate.video_id,
            defaults={
                **{field: getattr(candidate, field) for field in HEADERS if field != "video_id"},
                "imported_by": actor,
            },
        )
        counts["created" if created else "duplicate"] += 1
    return counts
