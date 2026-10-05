"""광고주 관계의 API 파생 사용은 제공자의 목적별 승인 전까지 중지한다."""

from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import ReleaseApproval
from .services import approval_valid

PURPOSE_GUARD_CAPABILITY = "advertiser-purpose-guard-v1"
ADVERTISER_SCOPE = "advertiser-relationships:v1"
HOLD_REASON = "YouTube 광고주 관계 추출·출력·공개에 대한 제공자 승인 범위가 확인되지 않았습니다."
YOUTUBE_ORIGIN_ACTION = "YouTube 광고 근거 출처 보존"
YOUTUBE_ORIGIN_ACTIONS = ("수집 영상 검수", "브랜드 조사 검수", YOUTUBE_ORIGIN_ACTION)
_write_state = ContextVar("advertiser_derivation_write", default=None)


@contextmanager
def advertiser_write():
    """자원 잠금 대기 후 승인과 commit을 직렬화한다. 중첩 쓰기는 한 번 검증한다."""
    if _write_state.get() is not None:
        yield
        return
    state = {"required": False}
    with transaction.atomic():
        token = _write_state.set(state)
        try:
            yield
            if state["required"]:
                # 최초 판정에서 이 행을 잠그면 자원 잠금 -> 승인 취소 순서와
                # 교착할 수 있다. 모든 자원 잠금/쓰기가 끝난 뒤 최종 검증한다.
                ReleaseApproval.objects.select_for_update().filter(
                    kind=ReleaseApproval.Kind.YOUTUBE
                ).first()
                if not advertiser_derivation_allowed():
                    raise ValidationError(HOLD_REASON)
        finally:
            _write_state.reset(token)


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
    state = _write_state.get()
    if state is not None:
        state["required"] = True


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
