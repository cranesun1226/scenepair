"""v1 자동 법인 공개를 원문 광고주 관계로 교체할 때의 좁은 종료 정책."""

from datetime import timedelta

from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from compliance.advertiser_policy import advertiser_write

from .directory_services import require_directory_manager, transition_entries
from .models import (
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    CompanyLogoReview,
    OperationLog,
)
from .video_identity import YOUTUBE_VIDEO_URL_RE

LEGACY_PUBLICATION_ACTION = "미가입 기업 공개"
LEGACY_PUBLICATION_REASON = "자동 PPL 공식 근거·로고 검증"
LEGACY_AUTOMATIC_ORIGIN_ACTION = "이전 자동 PPL 법인 출처 보존"
LEGACY_MANUAL_ORIGIN_ACTION = "이전 자동 법인의 독립 수동 관리 출처 보존"
RETIREMENT_REASON = "원문 광고주 정책 전환 · 이전 자동 법인의 유효한 광고 근거 없음"


def static_origin_q(action):
    return Q(action=action, actor=None, business=None, offer=None, reason="")


def automatic_origin_q():
    return Q(action=LEGACY_PUBLICATION_ACTION, reason=LEGACY_PUBLICATION_REASON) | static_origin_q(
        LEGACY_AUTOMATIC_ORIGIN_ACTION
    )


def current_automatic_source_q(prefix="automatic_context__candidate__"):
    """자동 관계만 명시적 제외·무효 원문을 숨긴다. 원문 없는 이전 근거는 보존한다."""
    now = timezone.now()
    snapshot = prefix + "research_snapshot__"
    return ~Q(**{prefix + "status": "IGNORED"}) & (
        Q(**{prefix + "research_snapshot__isnull": True})
        | Q(
            **{
                snapshot + "available": True,
                snapshot + "paid_promotion": True,
                snapshot + "expires_at__gt": now,
                snapshot + "fetched_at__gt": now - timedelta(days=30),
                snapshot + "fetched_at__lte": now + timedelta(minutes=5),
            }
        )
    )


def legacy_automatic_profiles(*, queryset=None, company_ids=None, include_current=False):
    """독립 관리 근거가 없는 v1 자동 공개 프로필만 반환한다.

    include_current는 감사 로그 만료 직전 출처 보존에 사용한다. 공개 안전망과
    종료 작업은 기본값으로 마지막 유효한 v1 근거가 사라진 기업만 취급한다.
    원래 법인·회원·사람 검수 프로필이나 가입 인계 프로필은 포함하지 않는다.
    """
    from automation.models import (
        AutomaticBrand,
        BrandSuggestion,
        EvidenceContext,
        OfficialSourceCandidate,
    )

    query = queryset if queryset is not None else CompanyDirectoryEntry.objects.all()
    query = query.filter(status="PUBLISHED", origin="MANUAL", observed_identity_key=None)
    if company_ids is not None:
        query = query.filter(pk__in=company_ids)
    logs = OperationLog.objects.filter(directory_entry_id=OuterRef("pk"))
    human_logs = logs.filter(
        Q(action__in=["광고주 기업 등록", "광고주 기업 수정"])
        | static_origin_q(LEGACY_MANUAL_ORIGIN_ACTION)
    )
    human_publication = logs.filter(action=LEGACY_PUBLICATION_ACTION).exclude(
        reason=LEGACY_PUBLICATION_REASON
    )
    query = (
        query.alias(
            _legacy_auto_published=Exists(logs.filter(automatic_origin_q())),
            _legacy_auto_brand=Exists(AutomaticBrand.objects.filter(company_id=OuterRef("pk"))),
            _legacy_human_edit=Exists(human_logs),
            _legacy_human_publication=Exists(human_publication),
            _legacy_official_review=Exists(
                OfficialSourceCandidate.objects.filter(
                    company_id=OuterRef("pk"), approved_review__isnull=False
                )
            ),
            _legacy_human_suggestion=Exists(
                BrandSuggestion.objects.filter(
                    company_id=OuterRef("pk"), status="CONFIRMED", reviewed_at__isnull=False
                )
            ),
            _legacy_human_evidence=Exists(
                EvidenceContext.objects.filter(company_id=OuterRef("pk"), reviewed_at__isnull=False)
            ),
            _legacy_manual_evidence=Exists(
                CompanyAdvertisingEvidence.objects.filter(
                    entry_id=OuterRef("pk"), automatic_context__isnull=True
                )
            ),
            _legacy_logo_review=Exists(
                CompanyLogoReview.objects.filter(
                    candidate__entry_id=OuterRef("pk"),
                    reviewed_at__isnull=False,
                    rights_status="REVIEWED",
                ).exclude(rights_basis="")
            ),
        )
        .filter(
            linked_business=None,
            _legacy_auto_published=True,
            _legacy_auto_brand=True,
            _legacy_human_edit=False,
            _legacy_human_publication=False,
            _legacy_official_review=False,
            _legacy_human_suggestion=False,
            _legacy_human_evidence=False,
            _legacy_manual_evidence=False,
            _legacy_logo_review=False,
        )
        .order_by()
    )
    if include_current:
        return query
    now = timezone.now()
    current = CompanyAdvertisingEvidence.objects.filter(
        current_automatic_source_q(),
        entry_id=OuterRef("pk"),
        source="YOUTUBE",
        url__iregex=YOUTUBE_VIDEO_URL_RE,
        automatic_context__brand__company_id=OuterRef("pk"),
        automatic_context__policy_version=1,
        automatic_context__active=True,
        automatic_context__expires_at__gt=now,
        automatic_context__brand__expires_at__gt=now,
    )
    return query.filter(~Exists(current))


@advertiser_write()
def remember_legacy_automatic_origins(company_ids=None):
    """정확히 자동 전용인 기업의 비개인 출처 사실만 같은 행 잠금으로 보존한다.

    개인 작업 로그의 정상 TTL 삭제에 앞서 사용한다. 새 원문·개인 작업 이유·
    actor는 복사하지 않는다. 공개·검수·가입 인계 상태는 변경하지 않는다.
    """
    candidates = list(
        legacy_automatic_profiles(company_ids=company_ids, include_current=True).values_list(
            "pk", flat=True
        )
    )
    if not candidates:
        return 0
    list(
        CompanyDirectoryEntry.objects.filter(pk__in=candidates)
        .select_for_update(of=("self",))
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    recorded = 0
    for entry_id in (
        legacy_automatic_profiles(company_ids=candidates, include_current=True)
        .order_by("pk")
        .values_list("pk", flat=True)
    ):
        _, created = OperationLog.objects.get_or_create(
            directory_entry_id=entry_id,
            action=LEGACY_AUTOMATIC_ORIGIN_ACTION,
            actor=None,
            business=None,
            offer=None,
            reason="",
        )
        recorded += int(created)
    return recorded


@advertiser_write()
def remember_legacy_manual_origins(company_ids):
    """자동 법인을 사람이 독립 관리한 사실만 개인 감사 TTL과 분리한다."""
    from automation.models import AutomaticBrand

    logs = OperationLog.objects.filter(directory_entry_id=OuterRef("pk"))
    managed = Q(action__in=["광고주 기업 등록", "광고주 기업 수정"]) | (
        Q(action=LEGACY_PUBLICATION_ACTION) & ~Q(reason=LEGACY_PUBLICATION_REASON)
    )
    related = (
        CompanyDirectoryEntry.objects.filter(
            pk__in=company_ids, origin="MANUAL", observed_identity_key=None
        )
        .alias(
            _legacy_origin=Exists(logs.filter(automatic_origin_q())),
            _legacy_brand=Exists(AutomaticBrand.objects.filter(company_id=OuterRef("pk"))),
            _legacy_management=Exists(logs.filter(managed)),
        )
        .filter(_legacy_origin=True, _legacy_brand=True, _legacy_management=True)
    )
    candidates = list(related.order_by().values_list("pk", flat=True))
    list(
        CompanyDirectoryEntry.objects.filter(pk__in=candidates)
        .select_for_update(of=("self",))
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    recorded = 0
    for entry_id in related.filter(pk__in=candidates).order_by("pk").values_list("pk", flat=True):
        _, created = OperationLog.objects.get_or_create(
            directory_entry_id=entry_id,
            action=LEGACY_MANUAL_ORIGIN_ACTION,
            actor=None,
            business=None,
            offer=None,
            reason="",
        )
        recorded += int(created)
    return recorded


@advertiser_write()
def retire_legacy_automatic_profiles(actor, company_ids=None):
    """현재 운영자 권한으로 공개 종료·감사를 남긴다. 기존 거래 FK는 유지한다.

    TTL 호출자가 현재 설정된 운영자를 확보하지 못하면 None을 전달할 수 있다.
    그 경우 비개인 출처 사실만 보존하며 공개 API의 같은 좁은 정책이 노출을 막는다.
    권한 없는 사람이나 기업의 created_by를 운영자로 대신 사용하지 않는다.
    """
    if actor is not None:
        require_directory_manager(actor)
    remember_legacy_automatic_origins(company_ids)
    if actor is None:
        return 0
    candidates = list(
        legacy_automatic_profiles(company_ids=company_ids).values_list("pk", flat=True)
    )
    if not candidates:
        return 0
    # 잠금을 기다리는 사이 사람 검수·다른 영상 근거가 추가될 수 있어 다시 판단한다.
    list(
        CompanyDirectoryEntry.objects.filter(pk__in=candidates)
        .select_for_update(of=("self",))
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    eligible = legacy_automatic_profiles(company_ids=candidates)
    return transition_entries(actor, eligible, "hide", RETIREMENT_REASON)
