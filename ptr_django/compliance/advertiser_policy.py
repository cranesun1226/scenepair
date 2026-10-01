"""광고주 관계의 API 파생 사용은 제공자의 목적별 승인 전까지 중지한다."""

from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError

from .models import ReleaseApproval
from .services import approval_valid

ADVERTISER_SCOPE = "advertiser-relationships:v1"
HOLD_REASON = "YouTube 광고주 관계 추출·출력·공개에 대한 제공자 승인 범위가 확인되지 않았습니다."


def advertiser_derivation_allowed():
    if not (
        settings.YOUTUBE_DERIVED_TERMS_ACCEPTED
        and settings.YOUTUBE_ADVERTISER_DERIVATION_APPROVED
        and approval_valid(ReleaseApproval.Kind.YOUTUBE, scope_token=ADVERTISER_SCOPE)
    ):
        return False
    return True


def require_advertiser_derivation():
    if not advertiser_derivation_allowed():
        raise ValidationError(HOLD_REASON)


def youtube_evidence(item):
    host = (urlsplit(item.url).hostname or "").lower()
    return bool(
        item.candidate_id
        or item.source == "YOUTUBE"
        or any(host == domain or host.endswith("." + domain)
               for domain in ("youtube.com", "youtu.be", "youtube-nocookie.com"))
    )


def require_evidence_write(item):
    if youtube_evidence(item):
        require_advertiser_derivation()
        return
    # 기존 API 근거의 출처/URL/후보 연결을 함께 바꿔도 관문을 우회하지 못한다.
    if item.pk:
        previous = type(item).objects.filter(pk=item.pk).first()
        if previous and youtube_evidence(previous):
            require_advertiser_derivation()


def api_derived_entry(entry):
    if any(youtube_evidence(item) for item in entry.evidence.all()):
        return True
    # 근거 행을 지운 뒤 계정을 연결해 공개하는 경로도 알려진 출처로 검사한다.
    from advertiser_research.models import BrandSuggestion
    from matching.models import OperationLog

    return (
        BrandSuggestion.objects.filter(company=entry).exclude(status="IGNORED").exists()
        or OperationLog.objects.filter(directory_entry=entry,
            action__in=["수집 영상 검수", "브랜드 조사 검수"]).exists()
    )
