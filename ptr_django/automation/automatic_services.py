"""기계 판정의 서버 검증·기업 누적·공개. 사람 검수 필드를 기계로 채우지 않는다."""

import re
import uuid
from collections import Counter, defaultdict
from datetime import timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.db.models import F, Func, Q, Value
from django.db.models.functions import Lower
from django.utils import timezone

from compliance.advertiser_policy import advertiser_write
from matching.directory_services import transition_entries
from matching.models import (
    AdvertisingCandidate,
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    OperationLog,
)

from .automatic_contract import canonical, fingerprint, korean_video, valid_video
from .bundles import parsed_time
from .collection import require_manager
from .models import (
    AutomaticBrand,
    AutomaticDecision,
    AutomaticEvidence,
    AutomaticIdentityAnchor,
    AutomaticObservation,
    AutomaticSchedule,
    CollectionBatch,
    CollectionJob,
    CollectorState,
    VideoSnapshot,
)
from .youtube_advertiser_contract import (
    MODEL,
    PUBLIC_KINDS,
    VERSION,
    identity_anchor,
    identity_scopes,
    invalid_brand_name,
    name_key,
    observed_identity,
    relation_hold_reason,
    validate_video_advertisers,
)


def source_identity_profiles(prefix=""):
    """Only an explicit human handoff can reuse a curated profile for source observations."""
    return Q(**{prefix + "origin": "YOUTUBE"}) | Q(
        **{
            prefix + "origin": "MANUAL",
            prefix + "identity_handoff__source_identity_key": F(prefix + "observed_identity_key"),
        }
    )


def youtube_brand_key():
    """Python name_key와 같은 NFKC·소문자·공백 정규화(PostgreSQL UTF-8)."""
    normalized = Func("name", function="normalize", template="%(function)s(%(expressions)s, NFKC)")
    spaces = r"[\s" + "\x1c-\x1f\x85" + "]+"
    return Func(Lower(normalized), Value(spaces), Value(""), Value("g"), function="regexp_replace")


def lock_youtube_names(names):
    """행 생성 전에도 같은 이름의 수집·정리를 직렬화한다. 호출자는 트랜잭션을 소유한다."""
    if connection.vendor == "postgresql":
        # 전체 카탈로그 정리도 PG 공유 잠금 테이블을 소진하지 않도록 고정 버킷을 쓴다.
        # 충돌한 이름은 잠시 함께 기다릴 뿐이며, 같은 이름은 항상 같은 잠금을 공유한다.
        buckets = sorted(
            {int(fingerprint(["youtube-brand", name_key(name)])[:8], 16) % 256 for name in names}
        )
        with connection.cursor() as cursor:
            for bucket in buckets:
                cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [726260002, bucket])


def youtube_canonical_company(name):
    """같은 정규화 광고주명의 YOUTUBE 기업 중 가장 먼저 만든 기업. 무효 이름이거나 없으면 None."""
    if invalid_brand_name(name):
        return None
    return (
        CompanyDirectoryEntry.objects.select_for_update()
        .annotate(brand_key=youtube_brand_key())
        .filter(origin="YOUTUBE", observed_identity_key__isnull=False, brand_key=name_key(name))
        .order_by("created_at", "pk")
        .first()
    )


def _source_identity(name, links, channel_id, taken=frozenset(), by_name=True, strict_scope=False):
    """Resolve current or reviewed source profiles without guessing a company."""
    identity_key = observed_identity(name, links, channel_id)
    entry = (
        CompanyDirectoryEntry.objects.select_for_update(of=("self",))
        .filter(source_identity_profiles(), observed_identity_key=identity_key)
        .first()
    )
    scopes = identity_scopes(links, channel_id)
    channel_scope = "channel:" + channel_id
    anchors = [
        (
            identity_anchor(name, scope),
            "CHANNEL" if scope.startswith("channel:") else "LINK",
        )
        for scope in scopes
    ]
    channel_anchor = identity_anchor(name, channel_scope)
    host_anchors = [
        identity_anchor(
            name,
            channel_scope
            + ":host:"
            + (urlsplit(link["url"]).hostname or "").lower().removeprefix("www."),
        )
        for link in links
    ]
    if entry is None and not strict_scope:
        matches = set(
            AutomaticIdentityAnchor.objects.filter(
                source_identity_profiles("company__"), key__in=[key for key, _ in anchors]
            ).values_list("company_id", flat=True)
        )
        if not matches and host_anchors:
            # 같은 제작자·같은 명칭·같은 안내 호스트에 유일한 프로필만 있을 때
            # 상품·캠페인 경로 변경을 이어 간다. 다른 채널의 입점 경로는 합치지 않는다.
            matches = set(
                AutomaticIdentityAnchor.objects.filter(
                    source_identity_profiles("company__"),
                    key__in=host_anchors,
                    kind="CHANNEL_HOST",
                ).values_list("company_id", flat=True)
            )
        if not matches and any(kind == "LINK" for _, kind in anchors):
            channel_matches = set(
                AutomaticIdentityAnchor.objects.filter(
                    source_identity_profiles("company__"), key=channel_anchor, kind="CHANNEL"
                ).values_list("company_id", flat=True)
            )
            if len(channel_matches) == 1:
                old_profile = next(iter(channel_matches))
                if not AutomaticIdentityAnchor.objects.filter(
                    company_id=old_profile, kind="LINK"
                ).exists():
                    matches = channel_matches
        if len(matches) == 1:
            entry = CompanyDirectoryEntry.objects.select_for_update().get(pk=next(iter(matches)))
            identity_key = entry.observed_identity_key
    if by_name and (entry is None or entry.origin == "YOUTUBE"):
        # 같은 광고주명의 영상 기업은 한 기업으로 모은다. 채널·링크가 달라도 새 중복 기업을 만들지 않는다.
        canonical = youtube_canonical_company(name)
        # 같은 수집 실행에서 이미 이 기업에 붙은 근거는 같은 영상의 다른 범위 광고주로 보고 분리한다.
        if (
            by_name
            and canonical is not None
            and canonical.pk not in taken
            and (entry is None or canonical.pk != entry.pk)
        ):
            entry = canonical
            identity_key = canonical.observed_identity_key
    return {
        "entry": entry,
        "identity_key": identity_key,
        "anchors": anchors,
        "channel_anchor": channel_anchor,
        "host_anchors": host_anchors,
    }


def enabled():
    return settings.ADVERTISER_AUTOMATIC_ENABLED


def default_job_options():
    """정기 자동 작업과 재판정 작업이 같은 판정 옵션을 쓰도록 한 곳에서 만든다."""
    return {
        "version": VERSION,
        "advertiser_identity_version": VERSION,
        "refresh_feed_version": 1,
        "days": settings.ADVERTISER_AUTOMATIC_LOOKBACK_DAYS,
        "min_views": settings.ADVERTISER_AUTOMATIC_MIN_VIEWS,
        "target_language": settings.ADVERTISER_AUTOMATIC_TARGET_LANGUAGE,
        "title_source_version": 1,
        "paid_discovery_version": 1,
        "source_collection_version": 2,
    }


@transaction.atomic
def schedule_if_due():
    if not enabled():
        return
    state = CollectorState.objects.filter(
        pk=1, automatic_ready=True, seen_at__gt=timezone.now() - timedelta(seconds=240)
    ).first()
    if not state:
        return
    schedule, _ = AutomaticSchedule.objects.get_or_create(pk=1)
    schedule = AutomaticSchedule.objects.select_for_update().get(pk=schedule.pk)
    now = timezone.now()
    if schedule.next_run_at > now or CollectionJob.objects.filter(active_key=1).exists():
        return
    actor = get_user_model().objects.filter(pk=settings.ADVERTISER_AUTOMATIC_ACTOR_ID).first()
    if actor is None:
        return
    require_manager(actor)
    # 부분 수집은 같은 체크포인트로 재개하며 새 영상 구간은 worker가 우선 추가한다.
    prior = (
        CollectionJob.objects.filter(kind="automatic")
        .exclude(reason="self_channel_rejudge")
        .order_by("-created_at")
        .first()
    )
    # 수동 중지는 운영자가 명시적으로 재개할 때까지 유지한다.
    # 프로세스 교체는 finish에서 같은 작업을 QUEUED로 인계한다.
    if prior and prior.status == "STOPPED":
        return
    if (
        prior
        and prior.status == "FAILED"
        and prior.reason
        in {
            "keyInvalid",
            "accessNotConfigured",
            "forbidden",
            "authError",
            "insufficientPermissions",
            "llm_auth_failed",
            "llm_model_unavailable",
            "llm_not_configured",
        }
    ):
        return
    checkpoint = prior.checkpoint if prior and prior.status in {"PARTIAL", "FAILED"} else {}
    CollectionJob.objects.create(
        requested_by=actor,
        kind="automatic",
        options=default_job_options(),
        checkpoint=checkpoint,
    )
    schedule.next_run_at = now + timedelta(hours=1)
    schedule.last_started_at = now
    schedule.save()


def validate_record(record, *, refresh=False):
    if (
        not isinstance(record, dict)
        or not isinstance(record.get("video_id"), str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{11}", record["video_id"])
        or record.get("url") != "https://www.youtube.com/watch?v=" + record["video_id"]
    ):
        raise ValidationError("영상 식별자가 올바르지 않습니다.")
    if (
        type(record.get("available")) is not bool
        or record.get("paid_promotion") is not None
        and type(record["paid_promotion"]) is not bool
    ):
        raise ValidationError("영상 표시·유료 프로모션 정보를 확인해 주세요.")
    if record["available"] and (type(record.get("views")) is not int or record["views"] < 0):
        raise ValidationError("영상 조회수를 확인해 주세요.")
    for field, limit in (
        ("title", 300),
        ("description", 10000),
        ("channel_name", 200),
        ("channel_id", 64),
    ):
        if not isinstance(record.get(field, ""), str) or len(record.get(field, "")) > limit:
            raise ValidationError("영상 원문 크기를 확인해 주세요.")
    if valid_video(record) and not record.get("channel_id"):
        raise ValidationError("제작자 채널 식별자가 필요합니다.")
    fetched = parsed_time(record["fetched_at"])
    if fetched <= timezone.now() - timedelta(days=30):
        raise ValidationError("영상 원문이 만료되었습니다.")
    sources = record.get("supplemental_sources", [])
    if not isinstance(sources, list):
        raise ValidationError("제작자 댓글 원문 크기를 확인해 주세요.")
    from .automatic_contract import relation_source

    for index, source in enumerate(sources):
        if (
            not isinstance(source, dict)
            or source.get("kind") != "creator_comment"
            or relation_source(record, "creator_comment:" + str(index)) is None
        ):
            raise ValidationError("제작자 댓글 출처를 확인해 주세요.")
    return fetched


def public_relation_ids(candidate):
    from matching.advertisers import visible_advertisers, visible_ppl_q

    entry_ids = list(
        CompanyAdvertisingEvidence.objects.filter(candidate=candidate)
        .order_by()
        .values_list("entry_id", flat=True)
        .distinct()
    )
    if not entry_ids:
        return set()
    return set(
        CompanyAdvertisingEvidence.objects.filter(
            visible_ppl_q(prefix=""),
            candidate=candidate,
            entry_id__in=visible_advertisers(entry_ids=entry_ids).values("pk"),
        ).values_list("entry_id", flat=True)
    )


def supply_totals(receipts):
    """정식 접수 영수증의 공급량. worker heartbeat/completed는 공급 지표가 아니다."""
    result = {
        key: 0
        for key in (
            "newly_acquired_videos",
            "newly_public_videos",
            "updated_public_videos",
            "new_relations",
        )
    }
    for _, counts in receipts.order_by("pk").values_list("pk", "counts").distinct():
        for key in result:
            number = counts.get(key, 0)
            if type(number) is int and number >= 0:
                result[key] += number
    return result


@transaction.atomic
@advertiser_write()
def ingest(job, body):
    require_manager(job.requested_by)
    payload = body.get("result")
    if not isinstance(payload, dict):
        raise ValidationError("자동 판정 형식을 확인해 주세요.")
    digest = fingerprint(payload)
    key = uuid.UUID(body["key"])
    # 이미 접수된 이전 계약의 영수증도 그대로 재전송할 수 있다.
    receipt = CollectionBatch.objects.filter(job=job, key=key).first()
    if receipt:
        if receipt.digest != digest:
            raise ValidationError("재전송 내용이 다릅니다.")
        return receipt.counts
    if not enabled() or job.kind != "automatic":
        raise ValidationError("자동 조사 기능이 비활성 상태입니다.")
    if (
        job.options.get("version") != VERSION
        or payload.get("version") != VERSION
        or payload.get("model") != MODEL
    ):
        raise ValidationError("영상 광고주 수집기와 서버를 v2 계약으로 갱신해 주세요.")
    record = payload.get("record")
    refresh = (
        isinstance(record, dict)
        and AdvertisingCandidate.objects.filter(video_id=record.get("video_id")).exists()
    )
    fetched = validate_record(record, refresh=refresh)
    advertisers = payload.get("advertisers", [])
    normalization_reasons = []
    try:
        advertisers = validate_video_advertisers(
            record, advertisers, diagnostics=normalization_reasons
        )
    except (ValueError, TypeError, KeyError, AttributeError):
        raise ValidationError("광고주 이름·홍보 원문·안내 링크가 일치하지 않습니다.") from None
    # 아직 행이 없는 같은 이름도 병렬 접수에서 하나만 생성한다. 다중 광고주는 일정한 순서로 잠근다.
    lock_youtube_names(item["name"] for item in advertisers)
    if not valid_video(record) and advertisers:
        raise ValidationError("유효하지 않은 영상에 광고주를 연결할 수 없습니다.")
    reason = payload.get("reason", "")
    if not isinstance(reason, str) or len(reason) > 64:
        raise ValidationError("자동 보류 사유가 올바르지 않습니다.")
    candidate, created = AdvertisingCandidate.objects.get_or_create(
        video_id=record["video_id"],
        defaults={"url": record["url"], "imported_by": job.requested_by},
    )
    candidate = AdvertisingCandidate.objects.select_for_update().get(pk=candidate.pk)
    public_before = public_relation_ids(candidate)
    prior_relations = set(
        CompanyAdvertisingEvidence.objects.filter(candidate=candidate).values_list(
            "entry_id", flat=True
        )
    )
    old = VideoSnapshot.objects.filter(candidate=candidate).first()
    diagnostics = payload.get("diagnostics", {})
    diagnostics = dict(diagnostics) if isinstance(diagnostics, dict) else {}
    if normalization_reasons:
        diagnostics["normalization"] = normalization_reasons
    comments = diagnostics.get("comments", {})
    comments = comments if isinstance(comments, dict) else {}
    collection = diagnostics.get("collection", {})
    collection = collection if isinstance(collection, dict) else {}
    partial = bool(
        diagnostics.get("rejected_count")
        or comments.get("errors")
        or normalization_reasons
        or not advertisers
        and valid_video(record)
        or comments.get("scope") == "deferred"
        or collection.get("analysis") == "partial"
    )
    # 댓글 호출 실패는 댓글 삭제를 뜻하지 않는다. 이전의 아직 유효한 제작자 댓글만
    # 원래 checked_at을 유지해 다음 재시도까지 보존한다. 확인 기한은 연장하지 않는다.
    if old and comments.get("errors") and not record.get("supplemental_sources"):
        from .automatic_contract import relation_source

        previous_sources = old.payload.get("supplemental_sources", [])
        if isinstance(previous_sources, list) and all(
            relation_source(old.payload, "creator_comment:" + str(index)) is not None
            for index in range(len(previous_sources))
        ):
            record = {**record, "supplemental_sources": previous_sources}
    if old and old.fetched_at > fetched:
        counts = {"preserved": 1}
        CollectionBatch.objects.create(job=job, key=key, digest=digest, counts=counts)
        return counts
    expires = fetched + timedelta(days=30)
    machine_owned = created or bool(
        old and old.automatic_created and hasattr(candidate, "automatic_observation")
    )
    if machine_owned and candidate.status == AdvertisingCandidate.Status.NEW:
        for field in ("title", "channel_name", "published_on"):
            setattr(
                candidate, field, record.get(field) or (None if field == "published_on" else "")
            )
    candidate.collected_at = fetched
    candidate.full_clean()
    candidate.save()
    VideoSnapshot.objects.update_or_create(
        candidate=candidate,
        defaults={
            "channel_id": record.get("channel_id", ""),
            "paid_promotion": record.get("paid_promotion"),
            "fetched_at": fetched,
            "expires_at": expires,
            "available": record.get("available", False),
            "payload": record,
            "automatic_created": machine_owned,
            "collection_job": job,
        },
    )
    eligible = (
        valid_video(record)
        and record.get("views", 0)
        >= job.options.get("min_views", settings.ADVERTISER_AUTOMATIC_MIN_VIEWS)
        and (job.options.get("target_language", "ko") != "ko" or korean_video(record))
    )
    accounted_names = {canonical(name) for item in advertisers for name in item["promoted_names"]}
    replaced = []
    prior_evidence = list(
        AutomaticEvidence.objects.filter(candidate=candidate).select_related("brand")
    )
    prior_name_companies = defaultdict(set)
    for previous in prior_evidence:
        prior_name_companies[name_key(previous.brand.brand)].add(previous.brand.company_id)
    scoped_partial = (
        old and partial and eligible and candidate.status != AdvertisingCandidate.Status.IGNORED
    )
    resolved_names, resolved_identities = {}, {}
    if scoped_partial:
        for item in advertisers:
            for name in item["promoted_names"]:
                lookup_key = observed_identity(name, item["links"], record["channel_id"])
                if lookup_key not in resolved_identities:
                    # 부분 재분석의 범위 판정은 링크 기준으로만 해석한다. 이름 통합을 쓰면 범위가 섞인다.
                    resolved_identities[lookup_key] = _source_identity(
                        name, item["links"], record["channel_id"], by_name=False
                    )["entry"]
                entry = resolved_identities[lookup_key]
                if entry:
                    resolved_names.setdefault(canonical(name), set()).add(entry.pk)
                # 정리 명령으로 옮긴 근거는 옛 기업 키 대신 보존된 원래 링크 범위로 찾는다.
                for previous in prior_evidence:
                    if (
                        canonical(name)
                        in {canonical(n) for n in [previous.brand.brand, *previous.promoted_names]}
                        and observed_identity(name, previous.source_links, record["channel_id"])
                        == lookup_key
                    ):
                        resolved_names.setdefault(canonical(name), set()).add(
                            previous.brand.company_id
                        )
    for previous in prior_evidence:
        shared_names = accounted_names.intersection(
            canonical(name) for name in [previous.brand.brand, *previous.promoted_names]
        )
        if not shared_names:
            continue
        if scoped_partial and previous.policy_version == VERSION:
            # A partial name match cannot retire another homonym's LINK scope.
            # Explicit source aliases use the same unambiguous profile lookup.
            if not any(
                previous.brand.company_id in resolved_names.get(name, ()) for name in shared_names
            ):
                continue
        replaced.append(previous.evidence_id)
    prior_v1_company_ids = {
        edge.brand.company_id
        for edge in prior_evidence
        if edge.policy_version == 1 and edge.brand.company_id
    }
    preserved = []
    if old and partial and eligible and candidate.status != AdvertisingCandidate.Status.IGNORED:
        from .youtube_advertiser_contract import grounded_text, youtube_source

        for previous in prior_evidence:
            if (
                previous.evidence_id in replaced
                or not previous.active
                or previous.expires_at <= timezone.now()
            ):
                continue
            if previous.policy_version != VERSION or youtube_source(
                old.payload, previous.source_field
            ) != youtube_source(record, previous.source_field):
                continue
            try:
                grounded_text(record, previous.brand.brand, previous.source_field, previous.excerpt)
            except (ValueError, TypeError):
                continue
            preserved.append(previous.evidence_id)
    # 유효한 영상에서 사람이 확인한 근거는 모델 재분석 실패로 지우지 않는다.
    # 삭제·유료 표시 제거·공개 조건 이탈·운영자 제외는 모든 자동 근거에 적용한다.
    stale = AutomaticEvidence.objects.filter(candidate=candidate)
    if eligible and candidate.status != AdvertisingCandidate.Status.IGNORED:
        stale = stale.filter(
            Q(evidence__research_context__isnull=True) | Q(evidence_id__in=replaced)
        )
    stale.exclude(evidence_id__in=preserved).update(active=False)
    completed, observed = 0, []
    # 이번 결과에서 이미 사용한 기업만 제외한다. 이전 근거까지 제외하면 통합 후 재수집이 역행한다.
    taken = set()
    name_counts = Counter(name_key(item["name"]) for item in advertisers)
    for item in advertisers:
        if not eligible:
            observed.append(
                {
                    **item,
                    "state": "HELD",
                    "reason": "below_views"
                    if record.get("views", 0)
                    < job.options.get("min_views", settings.ADVERTISER_AUTOMATIC_MIN_VIEWS)
                    else "outside_language",
                }
            )
            continue
        hold = relation_hold_reason(record, item)
        if hold:
            # 채널명 완전 일치·무효 이름은 모델 판정과 무관하게 보류한다.
            observed.append({**item, "state": "HELD", "reason": hold})
            continue
        if (
            candidate.status == AdvertisingCandidate.Status.IGNORED
            or item["kind"] not in PUBLIC_KINDS
        ):
            observed.append(
                {
                    **item,
                    "state": "HELD",
                    "reason": "operator_ignored"
                    if candidate.status == AdvertisingCandidate.Status.IGNORED
                    else "relationship_unconfirmed",
                }
            )
            continue
        identity = _source_identity(
            item["name"],
            item["links"],
            record["channel_id"],
            frozenset(taken),
            by_name=name_counts[name_key(item["name"])] == 1
            and len(prior_name_companies[name_key(item["name"])]) <= 1,
            strict_scope=name_counts[name_key(item["name"])] > 1,
        )
        entry, identity_key = identity["entry"], identity["identity_key"]
        anchors = identity["anchors"]
        channel_anchor, host_anchors = identity["channel_anchor"], identity["host_anchors"]
        if entry is None:
            entry = CompanyDirectoryEntry(
                name=item["name"],
                website="",
                origin="YOUTUBE",
                observed_identity_key=identity_key,
                logo_required=False,
                created_by=job.requested_by,
                updated_by=job.requested_by,
            )
            entry.full_clean()
            entry.save()
        elif entry.origin == "YOUTUBE" and entry.name == "영상 광고주 확인 필요":
            # 원문 만료로 지운 이름만 새 원문에서 복원한다. 사람이 변경한 이름은 보존한다.
            entry.name, entry.updated_by = item["name"], job.requested_by
            entry.full_clean()
            entry.save(update_fields=["name", "updated_by", "updated_at"])
        for anchor_key, kind in [
            *anchors,
            (channel_anchor, "CHANNEL"),
            *((key, "CHANNEL_HOST") for key in host_anchors),
        ]:
            AutomaticIdentityAnchor.objects.get_or_create(
                company=entry, key=anchor_key, defaults={"kind": kind}
            )
        prior_brand = (
            AutomaticBrand.objects.select_for_update().filter(identity_key=identity_key).first()
        )
        taken.add(entry.pk)
        brand, _ = AutomaticBrand.objects.update_or_create(
            identity_key=identity_key,
            defaults={
                "brand": item["name"],
                "company": entry,
                "website": "",
                "payload": {"origin": "YOUTUBE", "channel_id": record["channel_id"]},
                "verified_at": max(prior_brand.verified_at, fetched) if prior_brand else fetched,
                "expires_at": max(prior_brand.expires_at, expires) if prior_brand else expires,
            },
        )
        previous = AutomaticEvidence.objects.filter(candidate=candidate, brand=brand).first()
        evidence = (
            previous.evidence
            if previous
            else CompanyAdvertisingEvidence(
                entry=entry, candidate=candidate, url=candidate.url, source="YOUTUBE"
            )
        )
        evidence.title, evidence.channel_name, evidence.published_on = (
            record.get("title", ""),
            record.get("channel_name", ""),
            record.get("published_on") or None,
        )
        evidence.checked_on = fetched.date()
        evidence.full_clean()
        evidence.save()
        AutomaticEvidence.objects.update_or_create(
            candidate=candidate,
            brand=brand,
            defaults={
                "evidence": evidence,
                "product": item["product"],
                "excerpt": item["excerpt"],
                "keywords": item["keywords"],
                "source_field": item["source_field"],
                "source_links": item["links"],
                "promoted_names": item["promoted_names"],
                "verified_at": fetched,
                "expires_at": expires,
                "active": True,
                "policy_version": VERSION,
            },
        )
        if (
            entry.origin == "YOUTUBE"
            and settings.ADVERTISER_AUTOMATIC_PUBLISH_ENABLED
            and entry.status == "DRAFT"
        ):
            transition_entries(
                job.requested_by,
                CompanyDirectoryEntry.objects.filter(pk=entry.pk),
                "publish",
                reason="YouTube 원문 광고주·홍보 관계 확인",
            )
        completed += 1
        observed.append({**item, "state": "VERIFIED", "reason": ""})
    if candidate.status == AdvertisingCandidate.Status.IGNORED:
        reason = "operator_ignored"
    elif completed:
        reason = "partial_advertisers" if partial else ""
    elif not reason:
        reason = "relationship_unconfirmed" if advertisers else "advertiser_unidentified"
    state = "PARTIAL" if completed and partial else "VERIFIED" if completed else "HELD"
    clean_payload = {**payload, "advertisers": observed, "diagnostics": diagnostics}
    AutomaticObservation.objects.update_or_create(
        candidate=candidate,
        defaults={
            "state": state,
            "reason": reason,
            "digest": digest,
            "payload": clean_payload,
            "checked_at": fetched,
            "expires_at": expires,
        },
    )
    if prior_v1_company_ids:
        from matching.legacy_automatic_profiles import retire_legacy_automatic_profiles

        retire_legacy_automatic_profiles(job.requested_by, company_ids=prior_v1_company_ids)
    OperationLog.objects.create(
        actor=job.requested_by,
        action="자동 PPL 판정",
        reason=f"v{VERSION} · {state} · 광고주 {completed}건 · 구조 검토 {len(normalization_reasons)}건",
    )
    public_after = public_relation_ids(candidate)
    counts = {
        "newly_acquired_videos": int(
            valid_video(record) and not (old and valid_video(old.payload))
        ),
        "newly_public_videos": int(not public_before and bool(public_after)),
        "updated_public_videos": int(bool(public_before) and bool(public_after)),
        "new_relations": len(public_after - prior_relations),
        "completed": completed,
        "held": int(not completed),
        "videos": int(bool(completed)),
        "advertisers": completed,
        "partial": int(state == "PARTIAL"),
    }
    receipt = CollectionBatch.objects.create(job=job, key=key, digest=digest, counts=counts)
    AutomaticDecision.objects.create(
        receipt=receipt,
        candidate=candidate,
        state=state,
        reason=reason,
        checked_at=fetched,
        policy_version=VERSION,
    )
    return counts
