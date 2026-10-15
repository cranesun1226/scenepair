"""참여자에게만 제공하는 검색·자료·원문 조회. 민감한 조회값은 POST 본문으로 받는다."""

import hashlib
import re

from django.core import signing
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils.dateparse import parse_datetime
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from config.performance import JsonResponse

from . import rooms
from .api import surface_api
from .models import InquiryThread, Submission

PAGE = 20
URL = re.compile(r"https?://[^\s<>\"']+", re.I)


def parent_for(request, side, thread, *, lock=False):
    from .inquiries import get_inquiry
    from .views import get_offer

    kind, key = str(thread).split(":", 1)
    if kind == "session":
        from .chat_sessions import get_session

        return get_session(request.user, key, lock=lock)
    if kind == "offer":
        return get_offer(request, key, side, lock=lock)
    if kind == "inquiry":
        inquiry = get_inquiry(request, key, side, lock=lock)
        return (
            get_offer(request, inquiry.offer_id, side, lock=lock) if inquiry.offer_id else inquiry
        )
    raise ValidationError("대화 정보를 확인해 주세요.")


def position(value):
    if isinstance(value, bool):
        raise ValidationError("대화 위치를 확인해 주세요.")
    number = int(value)
    if not 0 < number <= 9223372036854775807:
        raise ValidationError("대화 위치를 확인해 주세요.")
    return number


def records_view(side):
    @surface_api(side)
    @require_POST
    @sensitive_post_parameters()
    def view(request):
        from .views import body, require_console_access

        require_console_access(request.user, side)
        data = body(request)
        parent = parent_for(request, side, data.get("thread", ""))
        operation = data.get("operation")
        query = str(data.get("query", "")).strip()
        if len(query) > 120:
            raise ValidationError("검색어는 120자 이하로 입력해 주세요.")
        scope = hashlib.sha256(
            f"{side}:{request.user.pk}:{type(parent).__name__}:{parent.pk}:{operation}:{query}:{data.get('kind')}".encode()
        ).hexdigest()
        salt = "chat-records:" + scope
        cursor = None
        if data.get("cursor"):
            try:
                cursor = signing.loads(data["cursor"], salt=salt, max_age=900)
            except signing.BadSignature:
                raise ValidationError("목록을 다시 불러와 주세요.") from None
        messages = parent.messages.select_related("reply_to")
        if operation == "context":
            target = messages.get(pk=position(data.get("message_id")))
            older = list(messages.filter(pk__lt=target.pk).order_by("-pk")[:20])[::-1]
            newer = list(messages.filter(pk__gt=target.pk).order_by("pk")[:20])
            rows = older + [target] + newer
            return JsonResponse(
                {
                    "items": [rooms.message_data(row, request.user) for row in rows],
                    "has_older": messages.filter(pk__lt=rows[0].pk).exists(),
                    "has_newer": messages.filter(pk__gt=rows[-1].pk).exists(),
                }
            )
        if operation == "search":
            if not query:
                return JsonResponse({"items": [], "next_cursor": None})
            messages = messages.filter(kind="TEXT", text__icontains=query)
            if cursor:
                messages = messages.filter(pk__lt=position(cursor))
            rows = list(messages.order_by("-pk")[: PAGE + 1])
            return JsonResponse(
                {
                    "items": [rooms.message_data(row, request.user) for row in rows[:PAGE]],
                    "next_cursor": signing.dumps(rows[PAGE - 1].pk, salt=salt)
                    if len(rows) > PAGE
                    else None,
                }
            )
        if operation != "materials" or data.get("kind") not in {"files", "links"}:
            raise ValidationError("조회 종류를 확인해 주세요.")
        if data["kind"] == "files":
            files = parent.files.filter(message__isnull=False).select_related("message")
            if cursor:
                at, key = cursor
                files = files.filter(
                    Q(created_at__lt=parse_datetime(at))
                    | Q(created_at=parse_datetime(at), pk__lt=key)
                )
            rows = list(files.order_by("-created_at", "-pk")[: PAGE + 1])
            return JsonResponse(
                {
                    "items": [
                        {
                            "file": rooms.file_data(row),
                            "message_id": row.message_id,
                            "side": row.message.side,
                            "created_at": row.created_at,
                            "source": "message",
                        }
                        for row in rows[:PAGE]
                    ],
                    "next_cursor": signing.dumps(
                        [rows[PAGE - 1].created_at.isoformat(), str(rows[PAGE - 1].pk)], salt=salt
                    )
                    if len(rows) > PAGE
                    else None,
                }
            )
        messages = messages.filter(kind="TEXT", text__iregex=r"https?://")
        submissions = (
            Submission.objects.none()
            if isinstance(parent, InquiryThread)
            else parent.submissions.exclude(url="")
        )
        if cursor:
            at, key, source = cursor
            date = parse_datetime(at)
            messages = messages.filter(
                Q(created_at__lt=date) | Q(created_at=date, pk__lt=key)
                if source == "message"
                else Q(created_at__lte=date)
            )
            submissions = submissions.filter(
                Q(created_at__lt=date) | Q(created_at=date, pk__lt=key)
                if source == "submission"
                else Q(created_at__lt=date)
            )
        rows = [
            (row.created_at, row.pk, "message", row)
            for row in messages.order_by("-created_at", "-pk")[: PAGE + 1]
        ]
        rows += [
            (row.created_at, row.pk, "submission", row)
            for row in submissions.order_by("-created_at", "-pk")[: PAGE + 1]
        ]
        rows.sort(key=lambda item: (item[0], item[2], item[1]), reverse=True)
        items = []
        for date, key, source, row in rows[:PAGE]:
            links = URL.findall(row.text) if source == "message" else [row.url]
            for url in dict.fromkeys(links):
                url = url.rstrip(".,;!?)）]")
                if not url.lower().startswith(("http://", "https://")):
                    continue
                items.append(
                    {
                        "url": url,
                        "message_id": key if source == "message" else None,
                        "submission_id": key if source == "submission" else None,
                        "thread": f"offer:{row.offer_id}" if source == "submission" else None,
                        "side": row.side if source == "message" else "creator",
                        "created_at": date,
                        "source": source,
                        "label": "대화 링크"
                        if source == "message"
                        else f"{row.get_kind_display()} v{row.version}",
                    }
                )
        last = rows[PAGE - 1] if len(rows) > PAGE else None
        return JsonResponse(
            {
                "items": items,
                "next_cursor": signing.dumps([last[0].isoformat(), last[1], last[2]], salt=salt)
                if last
                else None,
            }
        )

    return view
