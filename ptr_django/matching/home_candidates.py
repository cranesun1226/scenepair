"""짧게 재사용하는 첫 화면 후보 ID. 공개 내용과 접근 권한은 매번 DB에서 읽는다."""

from collections import defaultdict

from django.core.cache import cache
from django.db.models import Exists, OuterRef

from automation.models import AutomaticEvidenceCategory
from automation.ppl_categories import CLASSIFICATION_VERSION

from .advertisers import visible_advertisers
from .api import exclude_own_business
from .models import CompanyAdvertisingEvidence
from .ppl import CanonicalVideoId, canonical_evidence

CANDIDATE_TTL = 15


def candidate_key(user):
    return f"matching:home-feed-candidates:v2:{user.pk if user is not None else 'public'}"


def remember_candidates(user, groups, metadata):
    snapshot = {
        "groups": [(items[0]._video_id, tuple(item.pk for item in items)) for items in groups],
        "metadata": metadata,
    }
    try:
        if groups:
            cache.set(candidate_key(user), snapshot, timeout=CANDIDATE_TTL)
        else:
            cache.delete(candidate_key(user))
    except Exception:
        # 캐시 연결 실패가 정상 DB 조회 결과를 막지 않는다.
        pass


def current_video_groups(user, video_ids, *, category=""):
    """선택 영상에 새로 추가된 관계까지 포함해 공개 정책과 원문을 다시 조회한다."""
    from .home import feed_evidence
    from .home_video_filters import visible_video_views

    if not video_ids:
        return []
    # 기존 video_id 인덱스로 관계를 찾는다. 이전 슬롯의 빈 ID/수정 URL도 놓치지 않는다.
    evidence = canonical_evidence(CompanyAdvertisingEvidence.objects.filter(source="YOUTUBE"))
    identity = evidence.query.annotations["_video_id"]
    candidates = list(
        evidence.filter(identity.matching(video_ids)).order_by().values_list("pk", "entry_id")
    )
    if not candidates:
        return []
    entries = exclude_own_business(
        visible_advertisers(summary=True, entry_ids={entry_id for _, entry_id in candidates}), user
    )
    groups = defaultdict(list)
    selected = (
        feed_evidence(entries)
        .filter(pk__in=[pk for pk, _ in candidates])
        .annotate(_video_id=CanonicalVideoId(identity.corrections))
        .annotate(view_count=visible_video_views())
    )
    if category:
        selected = selected.annotate(
            category_match=Exists(
                AutomaticEvidenceCategory.objects.filter(
                    evidence__evidence_id=OuterRef("pk"),
                    evidence__category_version=CLASSIFICATION_VERSION,
                    category=category,
                )
            )
        )
    for item in selected:
        groups[item._video_id].append(item)
    return [groups[video_id] for video_id in video_ids if groups[video_id]]


def current_candidates(user):
    """후보 영상의 모든 현재 관계를 검증하고 원문을 새로 읽는다. 변경되면 전체 재조회."""
    try:
        snapshot = cache.get(candidate_key(user))
    except Exception:
        return None
    if not snapshot:
        return None
    video_ids = [video_id for video_id, _ in snapshot["groups"]]
    groups = current_video_groups(user, video_ids)
    current_ids = {items[0]._video_id: {item.pk for item in items} for items in groups}
    # 비공개·만료·새 광고주·다른 영상으로의 이동은 후보/집계까지 새로 계산한다.
    if any(
        current_ids.get(video_id, set()) != set(evidence_ids)
        for video_id, evidence_ids in snapshot["groups"]
    ):
        return None
    return snapshot["metadata"], groups
