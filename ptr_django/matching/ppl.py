"""영상 단위 탐색. 기업·브랜드 관계는 그대로 두고 같은 영상만 묶는다."""

from collections import defaultdict

from django.core.exceptions import EmptyResultSet
from django.db import connections
from django.db.models import BooleanField, Case, CharField, Count, F, Q, Value, When, Window
from django.db.models.functions import NullIf, RowNumber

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
    from .models import CompanyAdvertisingEvidence

    # The partial index finds old-slot/variant URLs before any public-policy joins.
    # Corrections are only ID expressions; the original queryset still decides access.
    for pk, url, stored in (
        CompanyAdvertisingEvidence.objects.using(evidence.db)
        .filter(source="YOUTUBE", video_identity_current=False)
        .order_by()
        .values_list("pk", "url", "video_id")
    ):
        if (video_id := canonical_video_id(url)) != (stored or None):
            corrections[pk] = video_id
    return evidence.annotate(_video_id=CanonicalVideoId(corrections))


def video_relations_sql(evidence, matches):
    """Compile independent search/topic memberships on the same public relations."""
    evidence = canonical_evidence(evidence)
    annotations = {
        key: Case(When(condition, then=True), default=False, output_field=BooleanField())
        for key, condition in (matches or {}).items()
    }
    relations = (
        evidence.annotate(**annotations)
        .filter(_video_id__isnull=False)
        .order_by()
        .values(
            video_key=F("_video_id"),
            published=F("visible_published_on"),
            confirmed=F("confirmed_at"),
            relation_pk=F("pk"),
            **{key: F(key) for key in annotations},
        )
    )
    try:
        sql, parameters = relations.query.get_compiler(using=evidence.db).as_sql()
    except EmptyResultSet:
        return None
    membership = (
        " AND ".join(
            f"video_key IN (SELECT video_key FROM eligible WHERE {connections[evidence.db].ops.quote_name(key)})"
            for key in annotations
        )
        or "TRUE"
    )
    return sql, parameters, membership


def video_page_plan(evidence, *, offset=0, limit=9, matches=None):
    """Count and select from one materialized set of public video representatives."""
    compiled = video_relations_sql(evidence, matches)
    if compiled is None:
        return {"total": 0, "video_ids": []}
    sql, parameters, membership = compiled
    statement = f"""
        WITH eligible AS MATERIALIZED ({sql}),
        videos AS MATERIALIZED (
            SELECT DISTINCT ON (video_key) video_key, published, confirmed, relation_pk
            FROM eligible WHERE {membership}
            ORDER BY video_key, published DESC NULLS LAST, confirmed DESC, relation_pk DESC
        )
        SELECT count(*), ARRAY(
            SELECT video_key FROM videos
            ORDER BY published DESC NULLS LAST, confirmed DESC, relation_pk DESC
            LIMIT %s OFFSET %s
        ) FROM videos
    """
    with connections[evidence.db].cursor() as cursor:
        cursor.execute(statement, (*parameters, limit, offset))
        total, video_ids = cursor.fetchone()
    return {"total": total, "video_ids": video_ids}


def video_membership_plan(evidence, *, matches=None, publication_window=None):
    """Cache membership/date buckets; confirmation timestamps stay in the DB.

    A video's representative is its greatest visible publication date followed
    by confirmation time/PK. Only relations at that greatest date can represent
    it. Keeping their IDs lets repeated verification reorder the requested date
    buckets without recalculating the full public catalog or its total.
    """
    compiled = video_relations_sql(evidence, matches)
    if compiled is None:
        return {"total": 0, "buckets": []}
    sql, parameters, _ = compiled
    quote = connections[evidence.db].ops.quote_name
    # Each filter may match a different relation, including an older one than
    # the representative. Aggregate them independently before selecting dates.
    filters = [
        f"bool_or({quote(key)}) OVER video AS matched_{index}"
        for index, key in enumerate(matches or {})
    ]
    annotations = ", " + ", ".join(filters) if filters else ""
    membership = " AND ".join(f"matched_{index}" for index in range(len(filters))) or "TRUE"
    if publication_window:
        membership += " AND best_published BETWEEN %s AND %s"
        parameters = (*parameters, *publication_window)
    statement = f"""
        WITH eligible AS MATERIALIZED ({sql}),
        ranked AS (
            SELECT *, max(published) OVER video AS best_published{annotations}
            FROM eligible WINDOW video AS (PARTITION BY video_key)
        )
        SELECT published, count(DISTINCT video_key), array_agg(relation_pk)
        FROM ranked
        WHERE {membership} AND published IS NOT DISTINCT FROM best_published
        GROUP BY published ORDER BY published DESC NULLS LAST
    """
    with connections[evidence.db].cursor() as cursor:
        cursor.execute(statement, parameters)
        rows = cursor.fetchall()
    return {
        "total": sum(row[1] for row in rows),
        "buckets": [{"size": size, "relations": ids} for _, size, ids in rows],
    }


def current_video_page_ids(plan, *, offset=0, limit=9, using="default", ordering="latest"):
    """Read the current representative/order for only the requested date buckets."""
    from django.db.models import DateTimeField
    from django.db.models.expressions import RawSQL
    from django.db.models.functions import Cast, Coalesce

    from .models import CompanyAdvertisingEvidence

    relation_ids, positions = [], []
    remaining, skip, local_offset = limit, offset, 0
    for position, bucket in enumerate(plan["buckets"]):
        if ordering == "latest" and skip >= bucket["size"]:
            skip -= bucket["size"]
            continue
        if not relation_ids:
            local_offset = skip
        relation_ids.extend(bucket["relations"])
        positions.extend([position] * len(bucket["relations"]))
        remaining -= bucket["size"] - skip
        skip = 0
        if ordering == "latest" and remaining <= 0:
            break
    if not relation_ids:
        return []
    relations = (
        canonical_evidence(
            CompanyAdvertisingEvidence.objects.using(using).filter(
                pk__in=RawSQL("SELECT unnest(%s::bigint[])", (relation_ids,))
            )
        )
        .order_by()
        .annotate(
            confirmed=Coalesce(
                "automatic_context__verified_at",
                "research_context__reviewed_at",
                Cast("checked_on", DateTimeField()),
            )
        )
        .values(video_key=F("_video_id"), relation_pk=F("pk"), confirmed=F("confirmed"))
    )
    if ordering == "views":
        from .home_video_filters import visible_video_views

        relations = relations.annotate(view_count=visible_video_views())
        local_offset = offset
    views_column = ", r.view_count" if ordering == "views" else ""
    views_order = "view_count DESC NULLS LAST, " if ordering == "views" else ""
    sql, parameters = relations.query.get_compiler(using=using).as_sql()
    statement = f"""
        WITH ordering_rows AS ({sql}),
        representatives AS (
            SELECT DISTINCT ON (r.video_key) r.video_key, b.position, r.confirmed, r.relation_pk{views_column}
            FROM ordering_rows r
            JOIN unnest(%s::bigint[], %s::integer[]) b(relation_pk, position)
                ON b.relation_pk = r.relation_pk
            WHERE r.video_key IS NOT NULL
            ORDER BY r.video_key, {views_order}r.confirmed DESC, r.relation_pk DESC
        )
        SELECT video_key FROM representatives
        ORDER BY {views_order}position, confirmed DESC, relation_pk DESC LIMIT %s OFFSET %s
    """
    with connections[using].cursor() as cursor:
        cursor.execute(statement, (*parameters, relation_ids, positions, limit, local_offset))
        return [row[0] for row in cursor.fetchall()]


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
