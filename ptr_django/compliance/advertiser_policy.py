"""광고주 정보 쓰기 트랜잭션과 출처 이력."""

from urllib.parse import urlsplit

from django.db import transaction

YOUTUBE_ORIGIN_ACTION = "YouTube 광고 근거 출처 보존"
YOUTUBE_ORIGIN_ACTIONS = ("수집 영상 검수", "브랜드 조사 검수", YOUTUBE_ORIGIN_ACTION)


def advertiser_write():
    """후보·기업·감사 기록을 하나의 트랜잭션으로 저장한다."""
    return transaction.atomic()


def youtube_evidence(item):
    host = (urlsplit(item.url).hostname or "").lower().rstrip(".")
    return bool(
        item.candidate_id
        or item.source == "YOUTUBE"
        or any(
            host == domain or host.endswith("." + domain)
            for domain in ("youtube.com", "youtu.be", "youtube-nocookie.com")
        )
    )


def api_derived_entry(entry):
    if any(youtube_evidence(item) for item in entry.evidence.all()):
        return True
    # 근거 행을 지운 뒤 계정을 연결해 공개하는 경로도 알려진 출처로 검사한다.
    from automation.models import BrandSuggestion
    from matching.models import OperationLog

    return (
        BrandSuggestion.objects.filter(company=entry).exclude(status="IGNORED").exists()
        or OperationLog.objects.filter(
            directory_entry=entry, action__in=YOUTUBE_ORIGIN_ACTIONS
        ).exists()
    )


def remember_youtube_origin(entry_id, *, using="default"):
    """기업에 연결된 내용 없는 출처 표식. 개인 감사/원문 보존 기간과 분리한다."""
    from matching.models import CompanyDirectoryEntry, OperationLog

    # 신규 공개와 삭제를 같은 기업 행으로 직렬화한다.
    entry = (
        CompanyDirectoryEntry.objects.using(using).select_for_update().filter(pk=entry_id).first()
    )
    if entry:
        OperationLog.objects.using(using).get_or_create(
            directory_entry=entry,
            action=YOUTUBE_ORIGIN_ACTION,
            actor=None,
            business=None,
            offer=None,
            reason="",
        )
