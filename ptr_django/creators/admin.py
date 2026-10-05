import json

from django.contrib import admin, messages
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.html import format_html

from config.admin_mixins import (
    ConfirmActionMixin,
    ProtectedAdmin,
    ReadOnlyAdmin,
    admin_change_link,
    status_badge,
)
from matching.services import log

from . import google
from .models import (
    Channel,
    CreatorProfile,
    DiscoveryAudience,
    DiscoveryMetric,
    MetricSnapshot,
    OAuthAttempt,
    OAuthGrant,
    PendingConnection,
    SyncJob,
    Video,
)
from .services import enqueue, remove_channel


def pretty_json(value):
    return format_html(
        "<pre class='ops-json'>{}</pre>",
        json.dumps(value, ensure_ascii=False, indent=2),
    )


class ChannelAttentionFilter(admin.SimpleListFilter):
    title = "운영 주의 항목"
    parameter_name = "attention"

    def lookups(self, request, model_admin):
        return [("reconnect", "재연결 필요 전체")]

    def queryset(self, request, queryset):
        if self.value() == "reconnect":
            return queryset.filter(
                status__in=[Channel.Status.PAUSED, Channel.Status.REAUTH_REQUIRED]
            )
        return queryset


@admin.register(CreatorProfile)
class CreatorProfileAdmin(ReadOnlyAdmin):
    list_display = ["user_link", "consent_badge", "consent_version", "consented_at"]
    list_filter = [("consented_at", admin.EmptyFieldListFilter), "consent_version"]
    search_fields = ["user__username", "user__first_name"]
    fields = ["user_link", "consent_badge", "consent_version", "consented_at"]
    readonly_fields = fields

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("user")

    @admin.display(description="회원", ordering="user__username")
    def user_link(self, obj):
        return admin_change_link(obj.user)

    @admin.display(description="동의 상태", ordering="consented_at")
    def consent_badge(self, obj):
        return (
            status_badge("동의 완료", "success")
            if obj.consented_at
            else status_badge("동의 전", "warning")
        )


@admin.register(OAuthAttempt)
class OAuthAttemptAdmin(ReadOnlyAdmin):
    list_display = ["id", "user_link", "mode", "consumed", "expiry_badge"]
    list_filter = ["mode", "consumed"]
    search_fields = ["user__username"]
    fields = [
        "id",
        "user_link",
        "mode",
        "target_channel",
        "masked_state",
        "masked_browser",
        "nonce_summary",
        "consumed",
        "expiry_badge",
        "expires_at",
    ]
    readonly_fields = fields

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("user")

    @admin.display(description="회원")
    def user_link(self, obj):
        return admin_change_link(obj.user)

    @admin.display(description="state 해시")
    def masked_state(self, obj):
        return f"{obj.state_hash[:8]}…"

    @admin.display(description="브라우저 해시")
    def masked_browser(self, obj):
        return f"{obj.browser_hash[:8]}…"

    @admin.display(description="nonce")
    def nonce_summary(self, obj):
        return f"{obj.nonce[:8]}…" if obj.nonce else "—"

    @admin.display(description="유효 상태")
    def expiry_badge(self, obj):
        if obj.consumed:
            return status_badge("사용 완료", "neutral")
        if obj.expires_at <= timezone.now():
            return status_badge("만료", "warning")
        return status_badge("유효", "success")


@admin.register(OAuthGrant)
class OAuthGrantAdmin(ReadOnlyAdmin):
    list_display = [
        "short_id",
        "user_link",
        "grant_badge",
        "channel_count",
        "expires_at",
        "updated_at",
    ]
    list_filter = ["active", "revoke_pending", "updated_at"]
    search_fields = ["user__username"]
    date_hierarchy = "updated_at"
    fields = [
        "id",
        "user_link",
        "masked_subject",
        "grant_badge",
        "scope_list",
        "token_presence",
        "expires_at",
        "revoke_pending",
        "revoke_at",
        "revoke_attempts",
        "linked_channels",
        "updated_at",
    ]
    readonly_fields = fields

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("user")
            .annotate(_channel_count=Count("channels", distinct=True))
        )

    @admin.display(description="권한 ID")
    def short_id(self, obj):
        return str(obj.pk)[:8]

    @admin.display(description="회원")
    def user_link(self, obj):
        return admin_change_link(obj.user)

    @admin.display(description="Google 주체")
    def masked_subject(self, obj):
        return f"{obj.subject[:6]}…{obj.subject[-4:]}" if obj.subject else "—"

    @admin.display(description="권한 상태", ordering="active")
    def grant_badge(self, obj):
        if obj.revoke_pending:
            return status_badge("철회 대기", "warning")
        return status_badge("활성", "success") if obj.active else status_badge("비활성", "neutral")

    @admin.display(description="연결 채널", ordering="_channel_count")
    def channel_count(self, obj):
        return obj._channel_count

    @admin.display(description="승인 범위")
    def scope_list(self, obj):
        return pretty_json(obj.scopes)

    @admin.display(description="토큰 보관 상태")
    def token_presence(self, obj):
        access = (
            status_badge("access 있음", "success")
            if obj.access_encrypted
            else status_badge("access 없음", "neutral")
        )
        refresh = (
            status_badge("refresh 있음", "success")
            if obj.refresh_encrypted
            else status_badge("refresh 없음", "warning")
        )
        return format_html("{} {}", access, refresh)

    @admin.display(description="연결된 채널")
    def linked_channels(self, obj):
        links = [admin_change_link(channel) for channel in obj.channels.all()[:30]]
        return format_html("<br>".join("{}" for _ in links), *links) if links else "—"


@admin.register(PendingConnection)
class PendingConnectionAdmin(ReadOnlyAdmin):
    list_display = ["short_id", "user_link", "target_channel", "expiry_badge"]
    search_fields = ["user__username"]
    fields = ["id", "user_link", "target_channel", "payload_presence", "expiry_badge", "expires_at"]
    readonly_fields = fields

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("user")

    @admin.display(description="대기 ID")
    def short_id(self, obj):
        return str(obj.pk)[:8]

    @admin.display(description="회원")
    def user_link(self, obj):
        return admin_change_link(obj.user)

    @admin.display(description="암호화 payload")
    def payload_presence(self, obj):
        return (
            status_badge("암호화 보관", "success")
            if obj.payload_encrypted
            else status_badge("없음", "neutral")
        )

    @admin.display(description="유효 상태")
    def expiry_badge(self, obj):
        return (
            status_badge("만료", "warning")
            if obj.expires_at <= timezone.now()
            else status_badge("유효", "success")
        )


@admin.register(Channel)
class ChannelAdmin(ConfirmActionMixin, ProtectedAdmin):
    list_display = [
        "channel_title",
        "user_link",
        "status_display",
        "subscriber_count",
        "avg_views_display",
        "last_synced_at",
        "next_sync_at",
        "failed_jobs",
    ]
    list_filter = [
        ChannelAttentionFilter,
        "status",
        "created_at",
        ("last_synced_at", admin.EmptyFieldListFilter),
    ]
    search_fields = ["metadata__title", "youtube_id", "user__username", "user__first_name"]
    date_hierarchy = "created_at"
    actions = ["enqueue_sync", "disconnect_channels"]
    fieldsets = [
        (
            "채널 식별",
            {
                "fields": [
                    "id",
                    "channel_title",
                    "user_link",
                    "youtube_id",
                    "status_display",
                    "grant_link",
                ]
            },
        ),
        (
            "수집 상태",
            {
                "fields": [
                    "subscriber_count",
                    "video_count",
                    "avg_views_display",
                    "snapshot_count",
                    "last_synced_at",
                    "next_sync_at",
                    "data_generation",
                    "failed_jobs",
                    "created_at",
                ]
            },
        ),
        (
            "원본 메타데이터",
            {"classes": ["collapse"], "fields": ["metadata_pretty", "metadata_at"]},
        ),
    ]
    readonly_fields = [
        "id",
        "channel_title",
        "user_link",
        "youtube_id",
        "status_display",
        "grant_link",
        "subscriber_count",
        "video_count",
        "avg_views_display",
        "snapshot_count",
        "last_synced_at",
        "next_sync_at",
        "data_generation",
        "failed_jobs",
        "created_at",
        "metadata_pretty",
        "metadata_at",
    ]

    def has_add_permission(self, request):
        return False

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("user", "grant")
            .annotate(
                _video_count=Count("videos", distinct=True),
                _snapshot_count=Count("snapshots", distinct=True),
                _failed_jobs=Count("jobs", filter=Q(jobs__status="FAILED"), distinct=True),
            )
        )

    @admin.display(description="채널명", ordering="youtube_id")
    def channel_title(self, obj):
        return obj.metadata.get("title") or obj.youtube_id or "연결 대기 채널"

    @admin.display(description="회원", ordering="user__username")
    def user_link(self, obj):
        return admin_change_link(obj.user)

    @admin.display(description="상태", ordering="status")
    def status_display(self, obj):
        tones = {
            Channel.Status.CONNECTED: "success",
            Channel.Status.REAUTH_REQUIRED: "danger",
            Channel.Status.PAUSED: "warning",
            Channel.Status.WITHDRAWN: "neutral",
        }
        return status_badge(obj.get_status_display(), tones.get(obj.status, "neutral"))

    @admin.display(description="Google 권한")
    def grant_link(self, obj):
        return admin_change_link(obj.grant) if obj.grant_id else "—"

    @admin.display(description="구독자")
    def subscriber_count(self, obj):
        value = obj.metadata.get("subscriber_count")
        try:
            return f"{int(value):,}" if value is not None else "—"
        except (TypeError, ValueError):
            return value or "—"

    @admin.display(description="평균 조회수", ordering="avg_views")
    def avg_views_display(self, obj):
        if obj.avg_views is None:
            return "미집계"
        return f"{obj.avg_views:,}"

    @admin.display(description="수집 영상", ordering="_video_count")
    def video_count(self, obj):
        return obj._video_count

    @admin.display(description="지표 스냅샷", ordering="_snapshot_count")
    def snapshot_count(self, obj):
        return obj._snapshot_count

    @admin.display(description="실패 작업", ordering="_failed_jobs")
    def failed_jobs(self, obj):
        return status_badge(str(obj._failed_jobs), "danger" if obj._failed_jobs else "neutral")

    @admin.display(description="YouTube 메타데이터")
    def metadata_pretty(self, obj):
        return pretty_json(obj.metadata)

    @admin.action(description="선택한 정상 채널을 지금 동기화", permissions=["change"])
    def enqueue_sync(self, request, queryset):
        queued = 0
        for channel in queryset.select_related("grant"):
            try:
                enqueue(channel.pk)
            except (google.ProviderError, Channel.DoesNotExist) as exc:
                self.message_user(
                    request,
                    f"{channel}: {getattr(exc, 'code', '동기화할 수 없습니다.')}",
                    messages.ERROR,
                )
            else:
                queued += 1
                log(request.user, f"채널 동기화 요청: {str(channel)[:80]}")
        if queued:
            self.message_user(request, f"{queued}개 채널의 동기화를 예약했습니다.")

    @admin.action(
        description="선택한 채널 연결 중지·재연결 요구(확인 필요)", permissions=["change"]
    )
    def disconnect_channels(self, request, queryset):
        confirmation = self.confirm_action(
            request,
            queryset,
            action_name="disconnect_channels",
            title="채널 수집을 중지하고 재연결을 요구할까요?",
            message=(
                "수집 영상·지표·대기 작업을 삭제하고 Google 권한 철회를 예약합니다. "
                "거래 기록을 위해 채널 골격은 남습니다."
            ),
            confirm_label="수집 중지 및 연결 해제",
        )
        if confirmation:
            return confirmation
        completed = 0
        for channel in queryset.select_related("user"):
            remove_channel(channel.pk, channel.user, keep_placeholder=True)
            completed += 1
            log(request.user, f"채널 운영 연결 해제: {str(channel)[:80]}")
        self.message_user(request, f"{completed}개 채널의 수집을 중지했습니다.", messages.WARNING)


@admin.register(Video)
class VideoAdmin(ReadOnlyAdmin):
    list_display = ["video_title", "channel_link", "youtube_id", "fetched_at"]
    list_filter = ["fetched_at"]
    search_fields = ["metadata__title", "youtube_id", "channel__metadata__title"]
    date_hierarchy = "fetched_at"
    fields = ["id", "video_title", "channel_link", "youtube_id", "metadata_pretty", "fetched_at"]
    readonly_fields = fields

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("channel")

    @admin.display(description="영상명")
    def video_title(self, obj):
        return obj.metadata.get("title") or obj.youtube_id

    @admin.display(description="채널")
    def channel_link(self, obj):
        return admin_change_link(obj.channel)

    @admin.display(description="수집 메타데이터")
    def metadata_pretty(self, obj):
        return pretty_json(obj.metadata)


@admin.register(MetricSnapshot)
class MetricSnapshotAdmin(ReadOnlyAdmin):
    list_display = ["channel_link", "report", "period", "payload_status", "collected_at"]
    list_filter = ["report", "period", "collected_at"]
    search_fields = ["channel__metadata__title", "channel__youtube_id", "report"]
    date_hierarchy = "collected_at"
    fields = [
        "id",
        "channel_link",
        "report",
        "period",
        "payload_status",
        "payload_pretty",
        "collected_at",
    ]
    readonly_fields = fields

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("channel")

    @admin.display(description="채널")
    def channel_link(self, obj):
        return admin_change_link(obj.channel)

    @admin.display(description="수집 결과")
    def payload_status(self, obj):
        value = obj.payload.get("status", "UNKNOWN")
        tone = "success" if value in ["AVAILABLE", "EMPTY_OR_LIMITED"] else "warning"
        return status_badge(value, tone)

    @admin.display(description="지표 payload")
    def payload_pretty(self, obj):
        return pretty_json(obj.payload)


@admin.register(DiscoveryMetric)
class DiscoveryMetricAdmin(ReadOnlyAdmin):
    list_display = [
        "channel",
        "content_type",
        "sample_count",
        "view_sum",
        "collected_at",
        "audience_available",
        "audience_at",
    ]
    list_filter = ["content_type", "audience_available"]
    list_select_related = ["channel"]
    readonly_fields = tuple(f.name for f in DiscoveryMetric._meta.fields)


@admin.register(DiscoveryAudience)
class DiscoveryAudienceAdmin(ReadOnlyAdmin):
    list_display = ["metric", "age_group", "gender", "percentage"]
    list_select_related = ["metric__channel"]
    readonly_fields = tuple(f.name for f in DiscoveryAudience._meta.fields)


@admin.register(SyncJob)
class SyncJobAdmin(ProtectedAdmin):
    list_display = [
        "short_id",
        "channel_link",
        "status_display",
        "attempts",
        "error_code",
        "run_at",
        "finished_at",
    ]
    list_filter = ["status", "error_code", "created_at"]
    search_fields = ["channel__metadata__title", "channel__youtube_id", "channel__user__username"]
    date_hierarchy = "created_at"
    fields = [
        "id",
        "channel_link",
        "status_display",
        "run_at",
        "attempts",
        "error_code",
        "lease_state",
        "created_at",
        "finished_at",
    ]
    readonly_fields = fields
    actions = ["retry_jobs"]

    def has_add_permission(self, request):
        return False

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("channel")

    @admin.display(description="작업 ID")
    def short_id(self, obj):
        return str(obj.pk)[:8]

    @admin.display(description="채널")
    def channel_link(self, obj):
        return admin_change_link(obj.channel)

    @admin.display(description="상태", ordering="status")
    def status_display(self, obj):
        tones = {
            SyncJob.Status.DONE: "success",
            SyncJob.Status.PENDING: "primary",
            SyncJob.Status.RUNNING: "primary",
            SyncJob.Status.PARTIAL: "warning",
            SyncJob.Status.FAILED: "danger",
        }
        return status_badge(obj.get_status_display(), tones.get(obj.status, "neutral"))

    @admin.display(description="lease")
    def lease_state(self, obj):
        if not obj.lease_token:
            return "—"
        state = "유효" if obj.lease_until and obj.lease_until > timezone.now() else "만료"
        return f"{state} · {str(obj.lease_token)[:8]}… · {obj.lease_until}"

    @admin.action(description="선택한 실패·부분 작업을 다시 동기화", permissions=["change"])
    def retry_jobs(self, request, queryset):
        queued = 0
        seen = set()
        for job in queryset.select_related("channel"):
            if job.status not in [SyncJob.Status.FAILED, SyncJob.Status.PARTIAL]:
                self.message_user(
                    request, f"{job}: 실패·부분 작업이 아니어서 건너뛰었습니다.", messages.WARNING
                )
                continue
            if job.channel_id in seen:
                continue
            seen.add(job.channel_id)
            try:
                enqueue(job.channel_id)
            except (google.ProviderError, Channel.DoesNotExist) as exc:
                self.message_user(
                    request, f"{job.channel}: {getattr(exc, 'code', '재시도 실패')}", messages.ERROR
                )
            else:
                queued += 1
                log(request.user, f"채널 동기화 재시도: {str(job.channel)[:80]}")
        if queued:
            self.message_user(request, f"{queued}개 채널의 재동기화를 예약했습니다.")
