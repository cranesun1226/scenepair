"""Slack으로 보내는 운영 알림 아웃박스.

사용자 요청은 DB 상태와 아웃박스만 같이 저장한다. 외부 Slack 호출은
matching-worker가 처리하여 Slack 장애가 가입·승인 흐름을 막지 않게 한다.
"""

from datetime import timedelta

import requests
import sentry_sdk
from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.urls import reverse
from django.utils import timezone

from .models import OperatorAlert

MAX_ATTEMPTS = 5
SEND_BATCH_SIZE = 30
RETRYABLE_ERRORS = {
    "fatal_error",
    "internal_error",
    "ratelimited",
    "rate_limited",
    "request_timeout",
    "service_unavailable",
    "temporarily_unavailable",
}


class SlackDeliveryError(Exception):
    def __init__(self, code, *, retryable=False, retry_after=None):
        super().__init__(code)
        self.code = str(code or "unknown_error")[:80]
        self.retryable = retryable
        self.retry_after = retry_after


def slack_enabled():
    return settings.SLACK_NOTIFICATIONS_ENABLED


def slack_ready(kind=None):
    if kind == OperatorAlert.Kind.UNLINKED_PITCH:
        return bool(
            settings.SLACK_PROPOSAL_NOTIFICATIONS_ENABLED
            and settings.SLACK_BOT_TOKEN
            and settings.SLACK_PROPOSAL_CHANNEL_ID
        )
    return bool(slack_enabled() and settings.SLACK_BOT_TOKEN and settings.SLACK_SIGNUP_CHANNEL_ID)


def alert_channel(alert):
    if alert.kind == OperatorAlert.Kind.UNLINKED_PITCH:
        return settings.SLACK_PROPOSAL_CHANNEL_ID
    return settings.SLACK_SIGNUP_CHANNEL_ID


def queue_unlinked_pitch_alert(offer):
    """원본 접수와 같은 트랜잭션에 보존. 외부 발송 설정이 없어도 운영 대기함에 남긴다."""
    if (
        offer.source != "CREATOR_PITCHED"
        or offer.advertiser.linked_business_id
        or offer.delivered_at
        or offer.closed_at
    ):
        return None
    alert, _ = OperatorAlert.objects.get_or_create(
        event_key=f"unlinked-pitch:{offer.pk}",
        defaults={
            "thread_key": f"offer:{offer.pk}",
            "kind": OperatorAlert.Kind.UNLINKED_PITCH,
            "offer": offer,
            "occurred_at": offer.created_at,
            "status": (
                OperatorAlert.Status.PENDING
                if slack_ready(OperatorAlert.Kind.UNLINKED_PITCH)
                else OperatorAlert.Status.BLOCKED
            ),
        },
    )
    return alert


def queue_business_alert(business, kind, occurred_at):
    """상태 전이의 안정적인 시각으로 중복 발송을 막는다."""
    if not slack_enabled():
        return None
    stamp = occurred_at.isoformat()
    alert, _ = OperatorAlert.objects.get_or_create(
        event_key=f"business:{business.pk}:{kind}:{stamp}",
        defaults={
            "thread_key": f"business:{business.pk}",
            "kind": kind,
            "business": business,
            "occurred_at": occurred_at,
        },
    )
    return alert


def _message_content(alert):
    messages = {
        OperatorAlert.Kind.UNLINKED_PITCH: (
            "📥 미연결 기업 역제안 접수",
            "Porturun이 제안을 접수했습니다. 담당자를 정하고 기업 연결을 검토하세요. 아직 기업에 전달된 것은 아닙니다.",
        ),
        OperatorAlert.Kind.BUSINESS_WAITLIST: (
            "🟠 광고주 심사 대기",
            "이메일 확인이 완료된 신규 신청입니다. 담당자 전화 심사가 필요합니다.",
        ),
        OperatorAlert.Kind.BUSINESS_NEEDS_INFO: (
            "🟡 광고주 보완 요청 기록",
            "운영자가 보완 요청을 기록했습니다. 검수 내용은 운영자 센터에서 확인하세요.",
        ),
        OperatorAlert.Kind.BUSINESS_RESUBMITTED: (
            "🔁 광고주 보완 재제출",
            "보완 요청을 받은 신청자가 정보를 다시 제출했습니다. 재검토가 필요합니다.",
        ),
        OperatorAlert.Kind.BUSINESS_APPROVED: (
            "🟢 광고주 승인 완료",
            "광고주 심사가 완료되어 서비스 이용이 열렸습니다.",
        ),
        OperatorAlert.Kind.BUSINESS_STARTED: (
            "🚀 승인 광고주 첫 이용 시작",
            "승인된 광고주가 인플루언서 탐색을 시작했습니다.",
        ),
    }
    return messages[alert.kind]


def _admin_url(alert):
    path = (
        reverse("admin:matching_matchoffer_change", args=[alert.offer_id])
        if alert.kind == OperatorAlert.Kind.UNLINKED_PITCH
        else reverse("admin:matching_businessaccount_change", args=[alert.business_id])
    )
    return settings.PUBLIC_SITE_URL.rstrip("/") + path


def _payload(alert, thread_ts):
    title, body = _message_content(alert)
    occurred = timezone.localtime(alert.occurred_at).strftime("%Y-%m-%d %H:%M KST")
    payload = {
        "channel": alert_channel(alert),
        "client_msg_id": str(alert.pk),
        "text": f"{title}. {body} 발생 시각 {occurred}.",
        "blocks": [
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*{title}*\n{body}"},
            },
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": f"발생 {occurred}"}],
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"<{_admin_url(alert)}|운영자 센터에서 확인>",
                },
            },
        ],
        "unfurl_links": False,
        "unfurl_media": False,
    }
    # 스레드 루트는 키를 생략해 최상위 메시지로 보낸다.
    if thread_ts:
        payload["thread_ts"] = thread_ts
    return payload


def _retry_after(response):
    try:
        return max(1, min(int(response.headers.get("Retry-After", "")), 3600))
    except (TypeError, ValueError):
        return None


def _post_message(alert, thread_ts):
    try:
        response = requests.post(
            "https://slack.com/api/chat.postMessage",
            headers={
                "Authorization": f"Bearer {settings.SLACK_BOT_TOKEN}",
                "Content-Type": "application/json; charset=utf-8",
            },
            json=_payload(alert, thread_ts),
            timeout=10,
        )
    except requests.RequestException as exc:
        raise SlackDeliveryError("network_error", retryable=True) from exc

    if response.status_code == 429:
        raise SlackDeliveryError("ratelimited", retryable=True, retry_after=_retry_after(response))
    if response.status_code >= 500:
        raise SlackDeliveryError(f"http_{response.status_code}", retryable=True)
    if response.status_code >= 400:
        raise SlackDeliveryError(f"http_{response.status_code}")
    try:
        result = response.json()
    except ValueError as exc:
        raise SlackDeliveryError("invalid_response", retryable=True) from exc
    if not result.get("ok"):
        code = str(result.get("error") or "unknown_error")
        raise SlackDeliveryError(code, retryable=code in RETRYABLE_ERRORS)
    if not result.get("ts"):
        raise SlackDeliveryError("missing_message_ts", retryable=True)
    return result


def _capture_terminal_failure(alert):
    with sentry_sdk.new_scope() as scope:
        scope.set_tag("operator_alert.kind", alert.kind)
        scope.set_tag("operator_alert.error_code", alert.last_error_code)
        scope.set_extra("operator_alert_id", str(alert.pk))
        sentry_sdk.capture_message("Slack operator alert delivery failed", level="error")


def dispatch_slack_alerts():
    ready_kinds = [kind for kind in OperatorAlert.Kind if slack_ready(kind)]
    if not ready_kinds:
        return 0
    OperatorAlert.objects.filter(status=OperatorAlert.Status.BLOCKED, kind__in=ready_kinds).update(
        status=OperatorAlert.Status.PENDING,
    )
    processed = 0
    for _ in range(SEND_BATCH_SIZE):
        with transaction.atomic():
            earlier_unsent = OperatorAlert.objects.filter(
                thread_key=OuterRef("thread_key"),
                status__in=[OperatorAlert.Status.PENDING, OperatorAlert.Status.FAILED],
                created_at__lt=OuterRef("created_at"),
            )
            alert = (
                OperatorAlert.objects.select_for_update(of=("self",), skip_locked=True)
                .select_related("business")
                .filter(status=OperatorAlert.Status.PENDING, kind__in=ready_kinds)
                .filter(Q(next_attempt_at__isnull=True) | Q(next_attempt_at__lte=timezone.now()))
                .annotate(has_earlier_unsent=Exists(earlier_unsent))
                .filter(has_earlier_unsent=False)
                .order_by("created_at")
                .first()
            )
            if not alert:
                return processed
            root = (
                OperatorAlert.objects.filter(
                    thread_key=alert.thread_key,
                    status=OperatorAlert.Status.SENT,
                )
                .exclude(slack_ts="")
                .order_by("created_at")
                .first()
            )
            try:
                result = _post_message(alert, root.slack_ts if root else "")
            except SlackDeliveryError as exc:
                alert.attempts += 1
                alert.last_error_code = exc.code
                if exc.retryable and alert.attempts < MAX_ATTEMPTS:
                    delay = exc.retry_after or 60 * (2**alert.attempts)
                    alert.next_attempt_at = timezone.now() + timedelta(seconds=delay)
                else:
                    alert.status = OperatorAlert.Status.FAILED
                    alert.next_attempt_at = None
                alert.save(
                    update_fields=[
                        "attempts",
                        "last_error_code",
                        "next_attempt_at",
                        "status",
                    ]
                )
                if alert.status == OperatorAlert.Status.FAILED:
                    _capture_terminal_failure(alert)
            except Exception:
                # 손상된 1건이 워커 전체를 멈추지 않게 실패로 남기고 다음으로 간다.
                alert.status = OperatorAlert.Status.FAILED
                alert.attempts += 1
                alert.last_error_code = "unexpected_error"
                alert.next_attempt_at = None
                alert.save(
                    update_fields=[
                        "status",
                        "attempts",
                        "last_error_code",
                        "next_attempt_at",
                    ]
                )
                _capture_terminal_failure(alert)
            else:
                alert.status = OperatorAlert.Status.SENT
                alert.channel_id = str(result.get("channel") or alert_channel(alert))
                alert.slack_ts = str(result["ts"])
                alert.sent_at = timezone.now()
                alert.next_attempt_at = None
                alert.last_error_code = ""
                alert.save(
                    update_fields=[
                        "status",
                        "channel_id",
                        "slack_ts",
                        "sent_at",
                        "next_attempt_at",
                        "last_error_code",
                    ]
                )
            processed += 1
    return processed
