"""홈 영상의 공개 메타데이터로 정렬·기간 조건을 해석한다."""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db.models import BigIntegerField, Case, CharField, Func, OuterRef, Subquery, When
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast
from django.utils import timezone

from .search import title_visible_q


def video_filters(parameters):
    ordering = parameters.get("ordering", "latest")
    days = parameters.get("days", "all")
    if ordering not in {"latest", "views"}:
        raise ValidationError("영상 정렬 조건을 확인해 주세요.")
    if days not in {"all", "7", "30"}:
        raise ValidationError("영상 기간은 전체·최근 7일·최근 30일 중 선택해 주세요.")
    return ordering, days


def publication_window(days):
    today = timezone.localdate()
    return (today - timedelta(days=int(days) - 1), today) if days != "all" else None


def visible_video_views():
    """URL로 확인한 같은 영상의 최신 유효 snapshot만 사용한다. 미확인은 NULL이다."""
    from automation.models import VideoSnapshot

    now = timezone.now()
    snapshots = (
        VideoSnapshot.objects.filter(
            candidate__video_id=OuterRef("_video_id"),
            available=True,
            paid_promotion=True,
            expires_at__gt=now,
            fetched_at__gt=now - timedelta(days=30),
            fetched_at__lte=now + timedelta(minutes=5),
        )
        .exclude(candidate__status="IGNORED")
        .alias(view_type=Func("payload__views", function="jsonb_typeof", output_field=CharField()))
        .annotate(
            count=Case(
                When(
                    view_type="number",
                    payload__views__regex=r"^[0-9]{1,18}$",
                    then=Cast(KeyTextTransform("views", "payload"), BigIntegerField()),
                ),
                output_field=BigIntegerField(),
            )
        )
        .order_by("-fetched_at", "-pk")
    )
    return Case(
        When(title_visible_q(), then=Subquery(snapshots.values("count")[:1])),
        output_field=BigIntegerField(),
    )
