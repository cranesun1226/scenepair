"""광고주 탐색의 동의된 시청자 구성과 비교용 추정치."""

import math
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import FloatField, OuterRef, Subquery, Sum
from django.utils import timezone

from creators.models import MetricSnapshot

from .models import ChannelAudienceSlice

CONSENT_VERSION = "discovery-v1"


def current_consent_version():
    return "discovery-v2" if settings.ADVERTISER_MONETIZATION_ENABLED else CONSENT_VERSION


ADULT_AGES = ("age18-24", "age25-34", "age35-44", "age45-54", "age55-64", "age65-")
GENDERS = ("all", "female", "male")
FRESH_DAYS = 30


def parse_target(query):
    ages = tuple(dict.fromkeys(query.getlist("age")))
    gender = query.get("gender", "all")
    if any(age not in ADULT_AGES for age in ages) or gender not in GENDERS:
        raise ValidationError("목표 시청자 연령·성별을 확인해 주세요.")
    return ages, gender


def audience_ready(channel, user=None, scope="audience"):
    profile = getattr(channel, "collaboration", None)
    ready = bool(
        settings.ADVERTISER_AUDIENCE_ENABLED
        and profile
        and profile.analytics_consent_version == current_consent_version()
        and profile.analytics_consented_at
        and channel.status == "CONNECTED"
    )
    if ready and user is not None:
        from compliance.sharing import sharing_allowed

        return sharing_allowed(channel, user, scope)
    return ready


def target_share_subquery(ages, gender, channel_field="pk"):
    if not ages:
        return None
    rows = ChannelAudienceSlice.objects.filter(
        channel_id=OuterRef(channel_field),
        age_group__in=ages,
        collected_at__gt=timezone.now() - timedelta(days=FRESH_DAYS),
    )
    if gender != "all":
        rows = rows.filter(gender=gender)
    return Subquery(
        rows.values("channel_id").annotate(total=Sum("percentage")).values("total")[:1],
        output_field=FloatField(),
    )


def target_cpv(price, avg_views, share):
    if not price or not avg_views or share is None or not math.isfinite(share) or share <= 0:
        return None
    return round(price / (avg_views * share / 100), 1)


def fresh_average_views(channel):
    if not channel.avg_views_at or channel.avg_views_at <= timezone.now() - timedelta(
        days=FRESH_DAYS
    ):
        return None
    return channel.avg_views


def report_payloads(channel, snapshots=None, user=None, allowed_scopes=None):
    if not audience_ready(channel):
        return {}
    wanted = {("summary", 28), ("summary", 90), ("demographics", 90), ("countries", 90)}
    rows = (
        snapshots
        if snapshots is not None
        else MetricSnapshot.objects.filter(
            channel=channel,
            report__in={name for name, _ in wanted},
            period__in={period for _, period in wanted},
            collected_at__gt=timezone.now() - timedelta(days=FRESH_DAYS),
        )
    )
    if allowed_scopes is None and user is not None:
        from compliance.sharing import allowed_scope_map

        allowed_scopes = allowed_scope_map(user, [channel.pk]).get(channel.pk, set())
        if channel.user_id == user.pk:
            allowed_scopes = {"summary", "audience", "countries"}
    permitted = {
        name
        for name, scope in (
            ("summary", "summary"),
            ("demographics", "audience"),
            ("countries", "countries"),
        )
        if allowed_scopes is None or scope in allowed_scopes
    }
    return {
        f"{row.report}_{row.period}": {**row.payload, "collected_at": row.collected_at}
        for row in rows
        if row.report in permitted
        and (row.report, row.period) in wanted
        and row.collected_at > timezone.now() - timedelta(days=FRESH_DAYS)
        and row.payload.get("status") == "AVAILABLE"
    }


def replace_audience_slices(channel_id, payload, collected_at):
    """수집 성공분만 색인한다. 제한·오류 보고서는 이전 추정치도 숨긴다."""
    ChannelAudienceSlice.objects.filter(channel_id=channel_id).delete()
    if payload.get("status") != "AVAILABLE":
        return
    slices = []
    seen = set()
    rows = payload.get("rows", [])
    if not isinstance(rows, list):
        return
    for row in rows:
        if not isinstance(row, dict):
            continue
        age, gender = row.get("ageGroup"), row.get("gender")
        try:
            percentage = float(row.get("viewerPercentage"))
        except (TypeError, ValueError):
            continue
        if age not in (*ADULT_AGES, "age13-17") or gender not in (
            "female",
            "male",
            "user_specified",
        ):
            continue
        if not math.isfinite(percentage) or not 0 <= percentage <= 100 or (age, gender) in seen:
            continue
        seen.add((age, gender))
        slices.append(
            ChannelAudienceSlice(
                channel_id=channel_id,
                age_group=age,
                gender=gender,
                percentage=percentage,
                collected_at=collected_at,
            )
        )
    ChannelAudienceSlice.objects.bulk_create(slices)
