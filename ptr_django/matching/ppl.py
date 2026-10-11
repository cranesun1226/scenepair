"""영상 단위 탐색. 기업·브랜드 관계는 그대로 두고 같은 영상만 묶는다."""

from collections import defaultdict

from django.db.models import Case, CharField, Count, F, Q, Value, When, Window
from django.db.models.functions import Concat, NullIf, RowNumber

from .video_identity import canonical_video_id


class CanonicalVideoId(Case):
    """URL이 바뀐 이전 슬롯의 파생 ID 보정과 인덱스 조회 조건을 함께 보존한다."""

    def __init__(self, corrections):
        self.corrections = corrections
        groups = defaultdict(list)
        for pk, video_id in corrections.items():
            groups[video_id].append(pk)
        super().__init__(
            *(When(pk__in=ids, then=Value(video_id)) for video_id, ids in groups.items()),
            default=NullIf(F("video_id"), Value("")),
            output_field=CharField(max_length=11),
        )

    def matching(self, video_ids):
        corrected = [pk for pk, video_id in self.corrections.items() if video_id in video_ids]
        return (Q(video_id__in=video_ids) & ~Q(pk__in=self.corrections)) | Q(pk__in=corrected)


def canonical_evidence(evidence):
    """일반 URL은 저장된 ID를 쓰고, 빈 값·이전 슬롯의 변경 URL만 정확히 보완한다.

    정규 URL과 저장 ID는 값 비교로 확인한다. 예외 URL만 Python으로 가져와 파싱하므로
    전체 목록의 원문이나 모델을 읽지 않고도 롤백 슬롯의 새 쓰기/수정과 호환된다.
    """
    if "_video_id" in evidence.query.annotations:
        return evidence
    corrections = {}
    standard_url = Concat(Value("https://www.youtube.com/watch?v="), F("video_id"))
    for pk, url, stored in (
        evidence.exclude(url=standard_url).order_by().values_list("pk", "url", "video_id")
    ):
        if (video_id := canonical_video_id(url)) != (stored or None):
            corrections[pk] = video_id
    return evidence.annotate(_video_id=CanonicalVideoId(corrections))


def video_count(evidence):
    return (
        canonical_evidence(evidence)
        .order_by()
        .aggregate(total=Count("_video_id", distinct=True))["total"]
    )


def video_page_ids(evidence, *, offset=0, limit=9):
    """영상 대표 근거를 SQL에서 정렬·페이지 처리한다."""
    evidence = canonical_evidence(evidence).filter(_video_id__isnull=False)
    ordering = [
        F("visible_published_on").desc(nulls_last=True),
        F("confirmed_at").desc(),
        F("pk").desc(),
    ]
    return list(
        evidence.annotate(
            _video_row=Window(RowNumber(), partition_by=[F("_video_id")], order_by=ordering)
        )
        .filter(_video_row=1)
        .order_by(*ordering)
        .values_list("_video_id", flat=True)[offset : offset + limit]
    )


def video_page(evidence, *, offset=0, limit=9):
    """페이지에 속한 영상의 모든 공개 관계만 읽는다."""
    evidence = canonical_evidence(evidence)
    video_ids = video_page_ids(evidence, offset=offset, limit=limit)
    if not video_ids:
        return []
    groups = defaultdict(list)
    # 저장된 ID/보정 PK로 좁혀 기존 인덱스를 쓰며, 페이지의 공개 여부도 다시 검증한다.
    identity = evidence.query.annotations["_video_id"]
    for item in evidence.filter(identity.matching(video_ids)):
        groups[item._video_id].append(item)
    return [groups[video_id] for video_id in video_ids if groups[video_id]]


def video_index(evidence):
    """이전 슬롯의 빈 파생 필드도 URL로 읽고, 선택한 영상의 원문만 나중에 가져온다."""
    groups = {}
    for pk, url in evidence.values_list("pk", "url"):
        video_id = canonical_video_id(url)
        if video_id:
            groups.setdefault(video_id, []).append(pk)
    return groups


def distinct_video_counts(evidence):
    """동일 기업의 여러 브랜드·URL 변형을 영상 한 편으로 센다."""
    return dict(
        canonical_evidence(evidence)
        .order_by()
        .values("entry_id")
        .annotate(total=Count("_video_id", distinct=True))
        .values_list("entry_id", "total")
    )


def grouped_evidence(evidence, groups, video_ids):
    ids = [pk for video_id in video_ids for pk in groups[video_id]]
    found = defaultdict(list)
    for item in evidence.filter(pk__in=ids):
        video_id = canonical_video_id(item.url)
        if video_id:
            found[video_id].append(item)
    return [found[video_id] for video_id in video_ids if found[video_id]]
