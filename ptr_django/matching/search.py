"""고정 업종 분류 없이 브랜드·제품·키워드·영상 제목으로 광고주와 PPL 영상을 찾는다.

만료되어 화면에서 숨기는 YouTube 원문(제목)은 검색에도 쓰지 않는다. 사용자 검색어는
결과 계산에만 쓰고 저장하거나 분석 이벤트로 보내지 않는다.
"""

import unicodedata
from datetime import timedelta

from django.db import connection
from django.db.models import (
    BooleanField,
    Case,
    Func,
    IntegerField,
    Min,
    Q,
    Value,
    When,
)
from django.utils import timezone

from automation.automatic_contract import keyword_key

from .models import CompanyAdvertisingEvidence, CompanyDirectoryEntry

KEYWORD_CHIPS = 3


class StringArrayMatch(Func):
    """배열의 문자열 값만 검색한다. JSON 키·괄호·다른 자료는 검색 근거가 아니다."""

    output_field = BooleanField()

    def as_sql(self, compiler, connection, **extra_context):
        names, names_params = compiler.compile(self.source_expressions[0])
        term, term_params = compiler.compile(self.source_expressions[1])
        compact, compact_params = compiler.compile(self.source_expressions[2])
        sql = f"""EXISTS (
            SELECT 1 FROM jsonb_array_elements(
                CASE WHEN jsonb_typeof({names})='array' THEN {names} ELSE '[]'::jsonb END
            ) AS promoted_name(value)
            WHERE jsonb_typeof(promoted_name.value)='string' AND (
                UPPER(promoted_name.value #>> '{{}}') LIKE UPPER({term}) OR
                UPPER(REPLACE(promoted_name.value #>> '{{}}', ' ', '')) LIKE UPPER({compact})
            )
        )"""
        return sql, [*names_params, *names_params, *term_params, *compact_params]


def string_array_q(field, term, compact, prefix=""):
    from automation.models import AutomaticEvidence

    pattern = "%" + connection.ops.prep_for_like_query(term) + "%"
    compact_pattern = "%" + connection.ops.prep_for_like_query(compact or term) + "%"
    found = AutomaticEvidence.objects.alias(
        _string_array_match=StringArrayMatch(field, Value(pattern), Value(compact_pattern))
    ).filter(_string_array_match=True)
    return Q(**{prefix + "pk__in": found.values("evidence_id")})


def promoted_name_q(term, compact, prefix=""):
    return string_array_q("promoted_names", term, compact, prefix)


def search_terms(value):
    """앞뒤 공백을 정리한 검색어와 띄어쓰기를 뺀 형태("선 크림" → "선크림")."""
    term = " ".join(str(value or "").split())[:120]
    return term, term.replace(" ", "")


def title_visible_q(prefix=""):
    now = timezone.now()
    return ~Q(**{prefix + "research_context__api_metadata_expires_at__lte": now}) & ~Q(
        **{prefix + "candidate__collected_at__lte": now - timedelta(days=30)}
    )


def keyword_q(term, compact, prefix=""):
    """저장된 키워드와 검색어 양쪽의 띄어쓰기를 무시하고 부분 일치를 찾는다."""
    return string_array_q("keywords", term, compact, prefix)


def product_q(term, prefix=""):
    return Q(**{prefix + "automatic_context__product__icontains": term}) | Q(
        **{prefix + "research_context__product__icontains": term}
    )


def evidence_match_q(term, compact, prefix=""):
    return (
        keyword_q(term, compact, prefix)
        | promoted_name_q(term, compact, prefix)
        | product_q(term, prefix)
        | Q(**{prefix + "automatic_context__brand__brand__icontains": term})
        | Q(**{prefix + "title__icontains": term}) & title_visible_q(prefix)
    )


def matching_evidence(term, compact):
    from .advertisers import visible_ppl_q

    return CompanyAdvertisingEvidence.objects.filter(
        visible_ppl_q(prefix=""), evidence_match_q(term, compact)
    )


def advertiser_search_ranks(term, compact):
    """검색 근거를 한 번 집계해 기업 ID와 순위만 반환한다. 공개 여부는 호출자가 확인한다."""
    rank = Case(
        When(
            Q(automatic_context__brand__brand__icontains=term) | promoted_name_q(term, compact),
            then=Value(0),
        ),
        When(keyword_q(term, compact) | product_q(term), then=Value(1)),
        default=Value(2),
        output_field=IntegerField(),
    )
    found = dict(
        matching_evidence(term, compact)
        .order_by()
        .values("entry_id")
        .annotate(rank=Min(rank))
        .values_list("entry_id", "rank")
    )
    for pk, rank in (
        CompanyDirectoryEntry.objects.filter(
            Q(name__icontains=term)
            | Q(description__icontains=term)
            | Q(products__icontains=term)
            | Q(website__icontains=term),
            status="PUBLISHED",
        )
        .order_by()
        .annotate(
            rank=Case(
                When(name__icontains=term, then=Value(0)),
                default=Value(2),
                output_field=IntegerField(),
            )
        )
        .values_list("pk", "rank")
    ):
        found[pk] = min(rank, found.get(pk, rank))
    return found


def match_reasons(entries, term, compact):
    """광고주마다 검색어가 맞은 이유 하나. 이름 > 브랜드 > 키워드 > 제품 > 영상 제목 > 소개 순이다."""
    ids = [entry.pk for entry in entries]
    reasons = {}
    lowered, compact_lowered = term.casefold(), compact.casefold()
    for entry in entries:
        if lowered in entry.name.casefold():
            reasons[entry.pk] = {"field": "name", "value": entry.name}
    found = {}
    for item in (
        matching_evidence(term, compact)
        .filter(entry_id__in=[pk for pk in ids if pk not in reasons])
        .select_related("automatic_context__brand", "research_context")
        .only(
            "entry_id",
            "title",
            "automatic_context__evidence_id",
            "automatic_context__brand_id",
            "automatic_context__brand__brand",
            "automatic_context__promoted_names",
            "automatic_context__keywords",
            "automatic_context__product",
            "research_context__evidence_id",
            "research_context__product",
        )
        .order_by("-checked_on", "-pk")
    ):
        automatic = getattr(item, "automatic_context", None)
        context = getattr(item, "research_context", None)
        brand = automatic.brand.brand if automatic else ""
        names = automatic.promoted_names if automatic else []
        promoted = next(
            (
                name
                for name in (names if isinstance(names, list) else [])
                if isinstance(name, str)
                and (
                    lowered in name.casefold()
                    or compact_lowered
                    and compact_lowered in name.casefold().replace(" ", "")
                )
            ),
            None,
        )
        keywords = automatic.keywords if automatic else []
        keyword = next(
            (
                value
                for value in keywords
                if lowered in value.casefold()
                or compact_lowered
                and compact_lowered in keyword_key(value)
            ),
            None,
        )
        product = (automatic.product if automatic else "") or (context.product if context else "")
        if brand and lowered in brand.casefold():
            reason = {"field": "brand", "value": brand, "priority": -2}
        elif promoted:
            reason = {"field": "brand", "value": promoted, "priority": -1}
        elif keyword:
            reason = {"field": "keyword", "value": keyword, "priority": 0}
        elif product and lowered in product.casefold():
            reason = {"field": "product", "value": product, "priority": 1}
        elif item.title and lowered in item.title.casefold():
            reason = {"field": "title", "value": item.title, "priority": 2}
        else:
            continue
        current = found.get(item.entry_id)
        if current is None or reason["priority"] < current["priority"]:
            found[item.entry_id] = reason
    for pk, reason in found.items():
        reasons.setdefault(pk, {"field": reason["field"], "value": reason["value"]})
    for entry in entries:
        if entry.pk not in reasons and (
            lowered in entry.description.casefold() or lowered in entry.products.casefold()
        ):
            reasons[entry.pk] = {"field": "description", "value": ""}
    return reasons


def keyword_spelling(value, previous=None):
    """같은 키워드의 관측 표기 중 짧은 정규화 표기를 선택해 조회 순서에 영향받지 않는다."""
    normalized = " ".join(unicodedata.normalize("NFKC", value).split())
    if previous is None:
        return normalized
    return min(previous, normalized, key=lambda text: (len(text), text.casefold(), text))


def top_keywords(entry_ids, limit=KEYWORD_CHIPS):
    """광고주별로 표시 가능한 자동 근거에 많이 붙은 키워드."""
    from automation.models import AutomaticEvidence

    now = timezone.now()
    from .legacy_automatic_profiles import current_automatic_source_q
    from .video_identity import canonical_video_id

    counts, spelling = {}, {}
    for entry_id, url, keywords in AutomaticEvidence.objects.filter(
        current_automatic_source_q("candidate__"),
        evidence__entry_id__in=entry_ids,
        active=True,
        expires_at__gt=now,
        brand__expires_at__gt=now,
    ).values_list("evidence__entry_id", "evidence__url", "keywords"):
        video_id = canonical_video_id(url)
        if not video_id:
            continue
        counter = counts.setdefault(entry_id, {})
        for value in keywords if isinstance(keywords, list) else []:
            key = keyword_key(value)
            counter.setdefault(key, set()).add(video_id)
            spelling[key] = keyword_spelling(value, spelling.get(key))
    return {
        entry_id: [
            spelling[key]
            for key, _ in sorted(counter.items(), key=lambda row: (-len(row[1]), spelling[row[0]]))[
                :limit
            ]
        ]
        for entry_id, counter in counts.items()
    }


def weekly_keywords(entries, since, limit=8, minimum=30):
    """최근 기간 영상에 많이 붙은 키워드. 표본이 적으면 순위를 만들지 않는다."""
    from automation.models import AutomaticEvidence

    now = timezone.now()
    from .legacy_automatic_profiles import current_automatic_source_q
    from .video_identity import canonical_video_id

    videos, spelling, sample_videos = {}, {}, set()
    for url, keywords in AutomaticEvidence.objects.filter(
        current_automatic_source_q("candidate__"),
        evidence__entry__in=entries.values("pk"),
        active=True,
        expires_at__gt=now,
        brand__expires_at__gt=now,
        verified_at__gte=since,
    ).values_list("evidence__url", "keywords"):
        candidate = canonical_video_id(url)
        if not candidate:
            continue
        sample_videos.add(candidate)
        for value in keywords if isinstance(keywords, list) else []:
            key = keyword_key(value)
            videos.setdefault(key, set()).add(candidate)
            spelling[key] = keyword_spelling(value, spelling.get(key))
    sample = len(sample_videos)
    ranked = sorted(videos.items(), key=lambda pair: (-len(pair[1]), spelling[pair[0]]))
    return {
        "sample": sample,
        "minimum": minimum,
        "items": (
            [{"keyword": spelling[key], "videos": len(found)} for key, found in ranked[:limit]]
            if sample >= minimum
            else []
        ),
    }
