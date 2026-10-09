"""고정 업종 분류 없이 브랜드·제품·키워드·영상 제목으로 광고주와 PPL 영상을 찾는다.

만료되어 화면에서 숨기는 YouTube 원문(제목)은 검색에도 쓰지 않는다. 사용자 검색어는
결과 계산에만 쓰고 저장하거나 분석 이벤트로 보내지 않는다.
"""

from datetime import timedelta

from django.db import connection
from django.db.models import (
    BooleanField,
    Case,
    Exists,
    Func,
    IntegerField,
    OuterRef,
    Q,
    TextField,
    Value,
    When,
)
from django.db.models.functions import Cast, Replace
from django.utils import timezone

from automation.automatic_contract import keyword_key

from .models import CompanyAdvertisingEvidence

KEYWORD_CHIPS = 3


class PromotedNameMatch(Func):
    """명칭 배열의 문자열만 검색한다. JSON 키·괄호·다른 자료는 검색 근거가 아니다."""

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


def promoted_name_q(term, compact, prefix=""):
    from automation.models import AutomaticEvidence

    pattern = "%" + connection.ops.prep_for_like_query(term) + "%"
    compact_pattern = "%" + connection.ops.prep_for_like_query(compact or term) + "%"
    found = AutomaticEvidence.objects.alias(
        _promoted_name_match=PromotedNameMatch(
            "promoted_names", Value(pattern), Value(compact_pattern)
        )
    ).filter(_promoted_name_match=True)
    return Q(**{prefix + "pk__in": found.values("evidence_id")})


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
    from automation.models import AutomaticEvidence

    stored = AutomaticEvidence.objects.alias(
        spaced=Cast("keywords", TextField()),
        compact=Replace(
            Cast("keywords", TextField()),
            Value(" ", output_field=TextField()),
            Value("", output_field=TextField()),
            output_field=TextField(),
        ),
    )
    found = Q(spaced__icontains=term)
    if compact:
        found |= Q(compact__icontains=compact)
    return Q(**{prefix + "pk__in": stored.filter(found).values("evidence_id")})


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


def search_advertisers(query, term, compact):
    """이름·소개가 맞거나 표시 가능한 PPL 근거가 맞는 광고주. 이름·브랜드 일치를 먼저 둔다."""
    from automation.models import AutomaticBrand

    brand = Exists(
        AutomaticBrand.objects.filter(
            company=OuterRef("pk"), brand__icontains=term, expires_at__gt=timezone.now()
        )
    )
    evidence = matching_evidence(term, compact).filter(entry=OuterRef("pk"))
    direct = Exists(evidence.filter(keyword_q(term, compact) | product_q(term)).values("pk"))
    promoted = Exists(evidence.filter(promoted_name_q(term, compact)).values("pk"))
    named = Q(name__icontains=term) | brand | promoted
    return query.filter(
        named
        | Q(description__icontains=term)
        | Q(products__icontains=term)
        | Q(website__icontains=term)
        | Exists(evidence.values("pk"))
    ).annotate(
        search_rank=Case(
            When(named, then=Value(0)),
            When(direct, then=Value(1)),
            default=Value(2),
            output_field=IntegerField(),
        )
    )


def match_reasons(entries, term, compact):
    """광고주마다 검색어가 맞은 이유 하나. 이름 > 브랜드 > 키워드 > 제품 > 영상 제목 > 소개 순이다."""
    from automation.models import AutomaticBrand

    ids = [entry.pk for entry in entries]
    reasons = {}
    lowered, compact_lowered = term.casefold(), compact.casefold()
    for entry in entries:
        if lowered in entry.name.casefold():
            reasons[entry.pk] = {"field": "name", "value": entry.name}
    for company, name in AutomaticBrand.objects.filter(
        company_id__in=ids, brand__icontains=term, expires_at__gt=timezone.now()
    ).values_list("company_id", "brand"):
        reasons.setdefault(company, {"field": "brand", "value": name})
    found = {}
    for item in (
        matching_evidence(term, compact)
        .filter(entry_id__in=[pk for pk in ids if pk not in reasons])
        .select_related("automatic_context", "research_context")
        .order_by("-checked_on", "-pk")
    ):
        automatic = getattr(item, "automatic_context", None)
        context = getattr(item, "research_context", None)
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
        if promoted:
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


def top_keywords(entry_ids, limit=KEYWORD_CHIPS):
    """광고주별로 표시 가능한 자동 근거에 많이 붙은 키워드."""
    from automation.models import AutomaticEvidence

    now = timezone.now()
    from .video_identity import canonical_video_id

    counts, spelling = {}, {}
    for entry_id, url, keywords in AutomaticEvidence.objects.filter(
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
            spelling.setdefault(key, value)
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
    from .video_identity import canonical_video_id

    videos, spelling, sample_videos = {}, {}, set()
    for url, keywords in AutomaticEvidence.objects.filter(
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
            spelling.setdefault(key, value)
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
