"""계정 유무와 무관한 광고주 탐색과 구체적인 역제안."""

import uuid
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import (
    Case,
    Count,
    DateField,
    Exists,
    F,
    Max,
    OuterRef,
    Prefetch,
    Q,
    Value,
    When,
)
from django.db.models.fields.json import KT
from django.db.models.functions import Cast, Substr
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.utils.http import quote_etag
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_POST

from creators.models import Channel, CreatorProfile
from creators.views import body, require_verified_creator

from .advertiser_services import approved_business, deliver_to_member, expire_pending
from .api import discovery_user, exclude_own_business, surface_api
from .discovery import open_offer_q, parse_page
from .models import CompanyAdvertisingEvidence, CompanyDirectoryEntry, MatchOffer, OperationLog
from .services import channel_participating, log
from .validation import clean_application_pitch
from .video_identity import public_video_q, public_video_url
from .views import offer_data


def visible_ppl_q(prefix="evidence__"):
    """화면에 보일 수 있는 YouTube PPL 근거. 비활성·만료된 자동 근거는 집계하지 않는다."""
    from .legacy_automatic_profiles import current_automatic_source_q

    now = timezone.now()

    def field(name):
        return prefix + name

    return (
        Q(**{field("source"): "YOUTUBE"})
        & public_video_q(prefix)
        & (
            Q(**{field("automatic_context__isnull"): True})
            | Q(
                **{
                    field("automatic_context__active"): True,
                    field("automatic_context__expires_at__gt"): now,
                    field("automatic_context__brand__expires_at__gt"): now,
                }
            )
            & current_automatic_source_q(field("automatic_context__candidate__"))
        )
    )


def public_advertiser_ids(*, entry_ids=None, user=None):
    """Disjoint manual/source branches let PostgreSQL plan each eligibility policy."""
    from automation.youtube_advertiser_contract import VERSION

    from .legacy_automatic_profiles import legacy_automatic_profiles

    now = timezone.now()
    if entry_ids is not None:
        entry_ids = tuple(entry_ids)
    # 원문 프로필의 수동 근거는 새 원문 확인을 대신하지 않는다. 기존 MANUAL 정책은 유지한다.
    current_youtube = CompanyAdvertisingEvidence.objects.filter(
        visible_ppl_q(prefix=""),
        automatic_context__active=True,
        automatic_context__policy_version=VERSION,
        automatic_context__brand__company_id=F("entry_id"),
        automatic_context__brand__identity_key=F("entry__observed_identity_key"),
        automatic_context__source_field__in=[
            "title",
            "description",
            "creator_comment:0",
            "creator_comment:1",
            "creator_comment:2",
            "creator_comment:3",
        ],
        automatic_context__candidate__research_snapshot__available=True,
        automatic_context__candidate__research_snapshot__paid_promotion=True,
        automatic_context__candidate__research_snapshot__expires_at__gt=now,
    ).exclude(automatic_context__excerpt="")
    if entry_ids is not None:
        current_youtube = current_youtube.filter(entry_id__in=entry_ids)
    base = (
        CompanyDirectoryEntry.objects.filter(status="PUBLISHED")
        .filter(Q(linked_business=None) | Q(linked_business__user__is_active=True))
        .order_by()
    )
    if entry_ids is not None:
        base = base.filter(pk__in=entry_ids)
    if user is not None:
        base = base.exclude(linked_business__user=user)
    manual = (
        base.exclude(origin="YOUTUBE")
        .exclude(website="")
        .exclude(pk__in=legacy_automatic_profiles(company_ids=entry_ids).values("pk"))
    )
    youtube = base.filter(origin="YOUTUBE", pk__in=current_youtube.order_by().values("entry_id"))
    return manual.values("pk").union(youtube.values("pk"), all=True)


def visible_advertisers(*, summary=False, entry_ids=None):
    """공개 기업. 요약/상세 모두 같은 DB 공개 집합을 사용한다."""
    from .legacy_automatic_profiles import current_automatic_source_q

    now = timezone.now()
    if entry_ids is not None:
        entry_ids = tuple(entry_ids)
    eligible = public_advertiser_ids(entry_ids=entry_ids)
    evidence_fields = (
        "entry_id",
        "source",
        "url",
        "title",
        "channel_name",
        "published_on",
        "checked_on",
        "candidate_id",
        "candidate__collected_at",
        "research_context__evidence_id",
        "research_context__product",
        "research_context__timestamp_seconds",
        "research_context__api_metadata_expires_at",
        "automatic_context__evidence_id",
        "automatic_context__brand_id",
        "automatic_context__product",
        "automatic_context__keywords",
        "automatic_context__source_links",
        "automatic_context__promoted_names",
        "automatic_context__expires_at",
        "automatic_context__brand__id",
        "automatic_context__brand__brand",
    )
    evidence = (
        CompanyAdvertisingEvidence.objects.select_related(
            "research_context", "candidate", "automatic_context__brand"
        )
        .filter(
            Q(automatic_context__isnull=True)
            | Q(
                automatic_context__active=True,
                automatic_context__expires_at__gt=now,
                automatic_context__brand__expires_at__gt=now,
            )
            & current_automatic_source_q()
        )
        .only(*evidence_fields)
        .order_by(F("published_on").desc(nulls_last=True), "-checked_on", "-pk")
    )
    if not summary:
        evidence = evidence.select_related(
            "entry__official_source_candidate__approved_review"
        ).only(
            *evidence_fields,
            "entry__official_source_candidate__approved_review__payload",
        )
    if summary:
        # 영상 요약과 공식 발표 요약을 별도로 한 개씩 보존한다.
        evidence = (
            evidence.filter(
                public_video_q(),
                source="YOUTUBE",
            )
            .alias(
                _visible_published=Case(
                    When(
                        Q(research_context__api_metadata_expires_at__lte=now)
                        | Q(candidate__collected_at__lte=now - timedelta(days=30)),
                        then=Value(None),
                    ),
                    default=F("published_on"),
                    output_field=DateField(),
                )
            )
            .order_by(F("_visible_published").desc(nulls_last=True), "-checked_on", "-pk")[:1]
        )
    query = (
        CompanyDirectoryEntry.objects.filter(pk__in=eligible)
        .select_related("linked_business__user", "logo")
        .defer("logo__content")
        .prefetch_related(
            Prefetch(
                "evidence",
                queryset=evidence,
                to_attr="list_evidence" if summary else None,
            ),
            *(
                [
                    Prefetch(
                        "evidence",
                        queryset=CompanyAdvertisingEvidence.objects.alias(
                            _official_payload=F(
                                "entry__official_source_candidate__approved_review__payload"
                            ),
                        )
                        .filter(
                            source="OTHER",
                            candidate=None,
                            entry__official_source_candidate__approved_review__isnull=False,
                            url=KT("_official_payload__campaign__source_url"),
                            title=Substr(KT("_official_payload__campaign__summary"), 1, 300),
                            checked_on=Cast(
                                KT("_official_payload__campaign__checked_on"), DateField()
                            ),
                        )
                        .filter(
                            Q(
                                published_on=Cast(
                                    KT("_official_payload__campaign__published_on"), DateField()
                                )
                            )
                            | Q(
                                published_on__isnull=True,
                                _official_payload__campaign__kind="BUSINESS_PROFILE",
                                _official_payload__campaign__published_on=None,
                            ),
                        )
                        .select_related(
                            "research_context",
                            "automatic_context__brand",
                            "entry__official_source_candidate__approved_review",
                        )
                        .only(
                            *evidence_fields,
                            "entry__official_source_candidate__approved_review__payload",
                        )
                        .order_by("-published_on", "-checked_on", "-pk")[:1],
                        to_attr="official_evidence",
                    )
                ]
                if summary
                else []
            ),
        )
    )
    return query.filter(pk__in=entry_ids) if entry_ids is not None else query


def logo_url(entry, side="creator"):
    logo = getattr(entry, "logo", None)
    return (
        f"/api/{'business' if side == 'business' else 'matching'}/advertisers/{entry.pk}/logo/?v={logo.version}"
        if logo
        else None
    )


def evidence_data(evidence):
    context = getattr(evidence, "research_context", None)
    automatic = getattr(evidence, "automatic_context", None)
    candidate = evidence.candidate
    expired = bool(
        context
        and context.api_metadata_expires_at
        and context.api_metadata_expires_at <= timezone.now()
    )
    expired = expired or bool(
        candidate
        and candidate.collected_at
        and candidate.collected_at <= timezone.now() - timedelta(days=30)
    )
    url = evidence.url
    if context and context.timestamp_seconds is not None:
        from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

        parsed = urlsplit(url)
        query = [(key, value) for key, value in parse_qsl(parsed.query) if key != "t"]
        query.append(("t", str(context.timestamp_seconds) + "s"))
        url = urlunsplit(parsed._replace(query=urlencode(query)))
    if evidence.source == "YOUTUBE":
        url = public_video_url(url) or ""
    source_label = evidence.get_source_display()
    official = (
        getattr(evidence.entry, "official_source_candidate", None)
        if evidence.source == "OTHER"
        else None
    )
    if evidence.source == "OTHER" and official and official.approved_review:
        payload = official.approved_review.payload
        if evidence.url == payload["campaign"]["source_url"] and evidence.candidate_id is None:
            from automation.official_sources import campaign_label

            source_label = campaign_label(payload)
    return {
        "source": evidence.source,
        "source_label": source_label,
        "url": url,
        "title": "" if expired else evidence.title,
        "channel_name": "" if expired else evidence.channel_name,
        "published_on": None if expired else evidence.published_on,
        "checked_on": evidence.checked_on,
        **(
            {
                "brand": automatic.brand.brand if not expired else "",
                "product": automatic.product if not expired else "",
                "source_links": automatic.source_links if not expired else [],
                "promoted_names": automatic.promoted_names if not expired else [],
                "keywords": automatic.keywords if not expired else [],
                "verification": "AUTOMATIC",
            }
            if automatic
            else {"product": context.product if not expired else "", "verification": "REVIEWED"}
            if context
            else {}
        ),
    }


def advertising_history(items):
    """기업 상세도 같은 영상의 여러 홍보명을 한 이력으로 보인다."""
    from .video_identity import canonical_video_id

    result, videos = [], {}
    for item in items:
        data = evidence_data(item)
        if item.source != "YOUTUBE":
            result.append(data)
            continue
        video_id = canonical_video_id(item.url)
        if not video_id:
            continue
        if video_id not in videos:
            videos[video_id] = {
                **data,
                "video_id": video_id,
                "promoted_names": [],
                "products": [],
                "source_links": [],
                "keywords": [],
            }
            result.append(videos[video_id])
        row = videos[video_id]
        for key, values in (
            ("promoted_names", data.get("promoted_names", []) or [data.get("brand", "")]),
            ("products", [data.get("product", "")]),
            ("keywords", data.get("keywords", [])),
            ("source_links", data.get("source_links", [])),
        ):
            for value in values:
                if value and value not in row[key]:
                    row[key].append(value)
    return result


def advertiser_data(entry, side="creator"):
    delivery_available = bool(approved_business(entry))
    return {
        "id": str(entry.pk),
        "name": entry.name,
        "origin": entry.origin,
        "website": entry.website,
        "description": entry.description,
        "products": entry.products,
        "logo_url": logo_url(entry, side),
        "account_linked": bool(entry.linked_business_id),
        "delivery_available": delivery_available,
        "eligible": not entry.linked_business_id or delivery_available,
        **(
            {
                "ppl_videos": entry.ppl_videos,
                "last_ppl_checked_on": entry.last_ppl_checked_on,
            }
            if hasattr(entry, "ppl_videos")
            else {}
        ),
        "evidence": advertising_history(
            entry.list_evidence + entry.official_evidence
            if hasattr(entry, "list_evidence")
            else entry.evidence.all()
        ),
    }


def mine_for(user, entries, channel_id=None):
    if user is None:
        return {}
    query = (
        MatchOffer.objects.filter(open_offer_q(), advertiser__in=entries, channel__user=user)
        .only("advertiser_id", "channel_id", "status", "expires_at")
        .order_by("-created_at")
    )
    if channel_id:
        query = query.filter(channel_id=channel_id)
    found = {}
    for offer in query:
        found.setdefault(
            offer.advertiser_id,
            {
                "offer_id": str(offer.pk),
                "channel_id": str(offer.channel_id),
                "status": offer.status,
                "status_label": offer.get_status_display(),
                "expires_at": offer.expires_at,
            },
        )
    return found


def ppl_statistics(entry_ids):
    """기업별 영상 수와 최근 확인일. 목록 본문 없이 집계용 열만 반환한다."""
    if not entry_ids:
        return {}
    from .ppl import canonical_evidence

    return {
        row["entry_id"]: row
        for row in canonical_evidence(
            CompanyAdvertisingEvidence.objects.filter(
                visible_ppl_q(prefix=""), entry_id__in=entry_ids
            )
        )
        .order_by()
        .values("entry_id")
        .annotate(videos=Count("_video_id", distinct=True), checked=Max("checked_on"))
    }


@surface_api("creator", public_beta=True)
@require_GET
def list_view(request):
    user = discovery_user(request)
    limit, offset = parse_page(request.GET)
    from .search import advertiser_search_ranks, match_reasons, search_terms, top_keywords

    keyword, compact = search_terms(request.GET.get("keyword", ""))
    ordering = request.GET.get("ordering", "recent")
    if ordering not in {"recent", "ppl", "videos"}:
        raise ValidationError("정렬 조건을 확인해 주세요.")
    ranks = advertiser_search_ranks(keyword, compact) if keyword else {}
    query = exclude_own_business(visible_advertisers(entry_ids=ranks if keyword else None), user)
    if user is not None and request.GET.get("hide_contacted") in {"1", "true"}:
        from .inquiries import active_q
        from .models import InquiryThread

        query = query.exclude(
            Exists(
                MatchOffer.objects.filter(
                    open_offer_q(), advertiser=OuterRef("pk"), channel__user=user
                )
            )
        ).exclude(
            Exists(
                InquiryThread.objects.filter(
                    active_q(), advertiser=OuterRef("pk"), channel__user=user
                )
            )
        )
    # 공개·검색·연락 조건은 요청당 한 번 평가한다. 소량의 ID만 보관하며 기업 본문은
    # 선택한 페이지에서만 읽는다. 정렬이 같은 경우 DB의 공개일/UUID 순서를 유지한다.
    shared_recent = (
        not keyword
        and ordering == "recent"
        and request.GET.get("hide_contacted") not in {"1", "true"}
    )
    if request.GET.get("counts_only") == "1" and not shared_recent:
        return JsonResponse({"total": query.count()})

    def recent_ids():
        return list(query.order_by("-published_at", "pk").values_list("pk", flat=True))

    if shared_recent:
        from .home_cache import shared_discovery

        # Membership/order only. Page hydration below rechecks current public
        # policy, and offers/contact threads are always loaded for this viewer.
        ids = shared_discovery(user, "advertisers", {}, recent_ids)
    else:
        ids = recent_ids()
    total = len(ids)
    if request.GET.get("counts_only") == "1":
        return JsonResponse({"total": total})
    statistics = {}
    if ordering in {"ppl", "videos"}:
        statistics = ppl_statistics(ids)

        def order_key(pk):
            stats = statistics.get(pk, {})
            checked = stats.get("checked")
            if ordering == "videos":
                return (
                    ranks.get(pk, 0),
                    -stats.get("videos", 0),
                    -(checked.toordinal() if checked else 0),
                )
            return (
                ranks.get(pk, 0),
                -(checked.toordinal() if checked else 0),
                -stats.get("videos", 0),
            )

        ids.sort(key=order_key)
    elif keyword:
        ids.sort(key=ranks.__getitem__)
    page_ids = ids[offset : offset + limit]
    selected = {
        entry.pk: entry
        for entry in exclude_own_business(
            visible_advertisers(summary=True, entry_ids=page_ids), user
        )
    }
    entries = [selected[pk] for pk in page_ids if pk in selected]
    if ordering == "recent":
        statistics = ppl_statistics(page_ids)
    for entry in entries:
        stats = statistics.get(entry.pk, {})
        entry.ppl_videos = stats.get("videos", 0)
        entry.last_ppl_checked_on = stats.get("checked")
    keywords = top_keywords([entry.pk for entry in entries]) if entries else {}
    reasons = match_reasons(entries, keyword, compact) if keyword and entries else {}
    mine = mine_for(user, entries, request.GET.get("channel_id"))
    from .inquiries import directory_contacts

    contacts = (
        directory_contacts(request, "creator", advertiser_ids=[entry.pk for entry in entries])
        if entries and user is not None
        else {}
    )
    return JsonResponse(
        {
            "advertisers": [
                {
                    **advertiser_data(entry),
                    "my_pitch": mine.get(entry.pk),
                    "contact_thread": contacts.get(str(entry.pk)),
                    "keywords": keywords.get(entry.pk, []),
                    "match": reasons.get(entry.pk),
                }
                for entry in entries
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
        }
    )


@surface_api("creator", public_beta=True)
@require_GET
def detail_view(request, advertiser_id):
    user = discovery_user(request)
    entry = exclude_own_business(visible_advertisers(entry_ids=[advertiser_id]), user).get(
        pk=advertiser_id
    )
    mine = mine_for(user, [entry], request.GET.get("channel_id"))
    from .inquiries import directory_contacts

    # 목록 밖에서 연 상세(홈·이전 링크)도 진행 중인 대화를 알아야 새 제안을 중복으로 열지 않는다.
    contacts = (
        directory_contacts(request, "creator", advertiser_ids=[entry.pk])
        if user is not None
        else {}
    )
    return JsonResponse(
        {
            "advertiser": {
                **advertiser_data(entry),
                "my_pitch": mine.get(entry.pk),
                "contact_thread": contacts.get(str(entry.pk)),
            }
        }
    )


def logo_view(side):
    @surface_api(side, cache_control="private, no-cache", public_beta=side == "creator")
    @require_GET
    def view(request, advertiser_id):
        from .views import require_console_access

        if side != "creator" or not settings.PUBLIC_BETA_ENABLED:
            require_console_access(request.user, side)
        # 로고 재검증은 공개 권한만 확인한다. 상세 이력·원문·기업 프로필을
        # 매 이미지 요청마다 로딩하지 않고, 304에는 이미지 본문도 읽지 않는다.
        entry = (
            visible_advertisers(entry_ids=[advertiser_id])
            .prefetch_related(None)
            .select_related(None)
            .select_related("logo")
            .only("id", "logo__id", "logo__version")
            .get(pk=advertiser_id)
        )
        logo = entry.logo
        etag = quote_etag(str(logo.version))
        response = (
            HttpResponse(status=304)
            if request.headers.get("If-None-Match") == etag
            else HttpResponse(bytes(logo.content), content_type="image/webp")
        )
        response["ETag"] = etag
        response["X-Content-Type-Options"] = "nosniff"
        return response

    return view


@surface_api("creator")
@require_POST
@sensitive_post_parameters()
@transaction.atomic
def pitch_view(request, advertiser_id):
    require_verified_creator(request.user)
    CreatorProfile.objects.select_for_update().get(user=request.user)
    data = body(request)
    entry = (
        visible_advertisers(entry_ids=[advertiser_id])
        .select_for_update(of=("self",))
        .exclude(linked_business__user=request.user)
        .get(pk=advertiser_id)
    )
    if entry.linked_business_id and not approved_business(entry):
        raise ValidationError("기업 정보를 확인 중입니다. 확인 후 제안해 주세요.")
    channel = Channel.objects.select_for_update().get(pk=data.get("channel_id"), user=request.user)
    if channel.status != "CONNECTED" or not channel_participating(channel):
        raise ValidationError("연결된 채널의 협업 조건을 먼저 등록해 주세요.")
    key = str(data.get("client_key", ""))
    try:
        uuid.UUID(key)
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("제안 요청 키를 확인해 주세요.") from None
    old = MatchOffer.objects.filter(channel=channel, client_key=key).first()
    if old:
        if old.advertiser_id != entry.pk or old.source != "CREATOR_PITCHED":
            raise ValidationError("다른 제안에서 사용한 요청 키입니다.")
        return JsonResponse({"offer": offer_data(old, "creator", request.user)})
    if "expected_delivery_available" in data and (
        type(data["expected_delivery_available"]) is not bool
        or data["expected_delivery_available"] != bool(approved_business(entry))
    ):
        return JsonResponse(
            {
                "error": "PROPOSAL_ROUTE_CHANGED",
                "detail": "제안 접수 경로가 변경되었습니다. 경로를 다시 확인하고 전달에 동의해 주세요.",
            },
            status=409,
        )
    expire_pending(entry, channel)
    old = MatchOffer.objects.filter(open_offer_q(), advertiser=entry, channel=channel).first()
    if old:
        return JsonResponse({"offer": offer_data(old, "creator", request.user), "existing": True})
    if data.get("delivery_consent") is not True:
        raise ValidationError("제안 정보의 기업 전달에 동의해 주세요.")
    if (
        OperationLog.objects.filter(
            actor=request.user,
            action="인플루언서 역제안 접수",
            created_at__gt=timezone.now() - timedelta(days=1),
        ).count()
        >= settings.MATCHING_MAX_PITCHES_PER_DAY
    ):
        raise ValidationError("오늘 역제안 가능한 횟수를 초과했습니다.")
    fee, code, idea, schedule, fields = clean_application_pitch(data)
    if not channel.collaboration.prices.filter(ppl_type=code).exists():
        raise ValidationError("채널이 제공하는 PPL 유형을 선택해 주세요.")
    offer = MatchOffer.objects.create(
        advertiser=entry,
        channel=channel,
        status="APPLIED",
        source="CREATOR_PITCHED",
        creator_fee=fee,
        ppl_type=code,
        idea=idea,
        available_schedule=schedule,
        shared_fields=fields,
        share_consented_at=timezone.now(),
        delivery_consented_at=timezone.now(),
        client_key=key,
    )
    from .inquiries import link_open_inquiry

    link_open_inquiry(offer)
    deliver_to_member(offer)
    from .slack import queue_unlinked_pitch_alert

    queue_unlinked_pitch_alert(offer)
    log(request.user, "인플루언서 역제안 접수", offer=offer)
    from config.analytics import capture_event

    capture_event(
        request,
        "offer_created",
        {"source": offer.source, "advertiser_id": entry.pk, "offer_id": offer.pk, "ppl_type": code},
    )
    return JsonResponse({"offer": offer_data(offer, "creator", request.user)}, status=201)


@surface_api("creator")
@require_GET
def legacy_company_view(request, business_id):
    from django.http import HttpResponseRedirect

    require_verified_creator(request.user)
    ids = CompanyDirectoryEntry.objects.filter(linked_business_id=business_id).values_list(
        "pk", flat=True
    )
    entry = visible_advertisers(entry_ids=ids).get(linked_business_id=business_id)
    return HttpResponseRedirect(f"/api/matching/advertisers/{entry.pk}/")


@surface_api("creator")
@require_GET
def legacy_logo_view(request, entry_id):
    return logo_view("creator")(request, entry_id)
