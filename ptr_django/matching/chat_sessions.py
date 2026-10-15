"""Persistent, participant-authorized 1:1 sessions, independent of collaboration lifecycle."""

from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, F, OuterRef, Q, Subquery, Value
from django.db.models.functions import Coalesce, Substr
from django.http import HttpResponse
from django.utils.http import content_disposition_header
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_POST

from config.performance import JsonResponse

from .api import surface_api
from .models import (
    ChatSession,
    ChatSessionMember,
    MatchOffer,
    Message,
    RoomFile,
    RoomReadCursor,
)


@transaction.atomic
def attach(parent):
    """An existing workflow is context, never a second room for the same two people."""
    if isinstance(parent, MatchOffer):
        from .views import business_offer_access_q

        if not MatchOffer.objects.filter(business_offer_access_q(), pk=parent.pk).exists():
            return None
    business = parent.advertiser.linked_business
    if not business or parent.channel.user_id == business.user_id:
        return None
    pair = sorted([parent.channel.user_id, business.user_id])
    if parent.chat_session_id:
        current = ChatSession.objects.get(pk=parent.chat_session_id)
        return current if [current.first_id, current.second_id] == pair else None
    session, _ = ChatSession.objects.get_or_create(first_id=pair[0], second_id=pair[1])
    for user_id in pair:
        ChatSessionMember.objects.get_or_create(session=session, user_id=user_id)
    type(parent).objects.filter(pk=parent.pk, chat_session__isnull=True).update(
        chat_session=session
    )
    parent.refresh_from_db(fields=["chat_session"])
    if parent.chat_session_id != session.pk:
        return None
    parent.messages.filter(session__isnull=True).update(session=session)
    parent.files.filter(session__isnull=True).update(session=session)
    return session


def adopt_late_writes(user):
    # Old slots do not know the additive session FK. A single indexed probe is
    # enough in the steady state; only their new rows need reconciliation.
    pending = Message.objects.filter(session__isnull=True).filter(
        Q(offer__chat_session__members__user=user) | Q(inquiry__chat_session__members__user=user)
    )
    if not pending.exists():
        return
    keys = set(pending.values_list("offer__chat_session_id", flat=True)) | set(
        pending.values_list("inquiry__chat_session_id", flat=True)
    )
    for session in ChatSession.objects.filter(pk__in=keys - {None}):
        adopt_legacy_writes(session)


def ensure(user, side):
    from .views import business_offer_access_q
    from .workspace_api import queries

    for query in queries(user, side, {}, include_archived=True):
        if query.model is MatchOffer:
            query = query.filter(business_offer_access_q())
        for parent in (
            query.filter(chat_session__isnull=True, advertiser__linked_business__isnull=False)
            .select_related("channel", "advertiser__linked_business")
            .iterator(chunk_size=100)
        ):
            attach(parent)
    adopt_late_writes(user)


def adopt_legacy_writes(session):
    # An older application slot may still write only the original workflow FK.
    # Keep IDs, text, payloads, file links, and timestamps intact during rollout.
    late = Message.objects.filter(session__isnull=True).filter(
        Q(offer__chat_session=session) | Q(inquiry__chat_session=session)
    )
    if late.exists():
        for member in session.members.all():
            if late.exclude(author_id=member.user_id).exists():
                ChatSessionMember.objects.filter(pk=member.pk).update(archived=False)
    for model in (Message, RoomFile):
        model.objects.filter(session__isnull=True).filter(
            Q(offer__chat_session=session) | Q(inquiry__chat_session=session)
        ).update(session=session)


def get_session(user, key, *, lock=False):
    query = ChatSession.objects.filter(Q(first=user) | Q(second=user))
    if lock:
        query = query.select_for_update()
    session = query.get(pk=key)
    # Membership cannot confer access to an unrelated pair.
    ChatSessionMember.objects.get_or_create(session=session, user=user)
    adopt_legacy_writes(session)
    return session


def unread_messages(user):
    own = ChatSessionMember.objects.filter(session_id=OuterRef("session_id"), user=user).values(
        "last_read_id"
    )[:1]
    offer_read = RoomReadCursor.objects.filter(offer_id=OuterRef("offer_id"), user=user).values(
        "last_read_id"
    )[:1]
    inquiry_read = RoomReadCursor.objects.filter(
        inquiry_id=OuterRef("inquiry_id"), user=user
    ).values("last_read_id")[:1]
    return (
        Message.objects.exclude(author=user)
        .annotate(
            _read=Coalesce(Subquery(own), Value(0)),
            _legacy=Coalesce(Subquery(offer_read), Subquery(inquiry_read), Value(0)),
        )
        .filter(pk__gt=F("_read"))
        .filter(pk__gt=F("_legacy"))
    )


def contexts(session, user, side):
    from .workspace_api import queries, summaries

    candidates = []
    for query in queries(user, side, {}, include_archived=True):
        candidates.extend(
            query.filter(chat_session=session)
            .order_by("-_activity", "-pk")
            .values("pk", "_kind", "_group", "_pinned", "_activity", "_archived")
        )
    candidates.sort(key=lambda row: (row["_activity"], str(row["pk"])), reverse=True)
    return summaries(candidates, user, side)


def grouped_contexts(session_ids, user, side):
    from .workspace_api import queries, summaries

    candidates = []
    for query in queries(user, side, {}, include_archived=True):
        candidates.extend(
            query.filter(chat_session_id__in=session_ids)
            .order_by("-_activity", "-pk")
            .values("pk", "chat_session_id", "_kind", "_group", "_pinned", "_activity", "_archived")
        )
    candidates.sort(key=lambda row: (row["_activity"], str(row["pk"])), reverse=True)
    refs = {f"{row['_kind']}:{row['pk']}": row["chat_session_id"] for row in candidates}
    grouped = {key: [] for key in session_ids}
    for row in summaries(candidates, user, side):
        grouped[refs[row["id"]]].append(row)
    return grouped


def peer_identities(user_ids, side):
    """The peer name/avatar must not change with the most recently active collaboration."""
    if side == "creator":
        from .models import BusinessAccount

        return {
            row["user_id"]: {"title": row["name"]}
            for row in BusinessAccount.objects.filter(user_id__in=user_ids).values(
                "user_id", "name"
            )
        }
    from creators.models import Channel

    return {
        row["user_id"]: {
            "title": row["metadata"].get("title", ""),
            "image": row["metadata"].get("thumbnail"),
        }
        for row in Channel.objects.filter(user_id__in=user_ids)
        .order_by("user_id", "created_at", "pk")
        .distinct("user_id")
        .values("user_id", "metadata")
    }


def summary(session, member, user, side, rows=None):
    rows = contexts(session, user, side) if rows is None else rows
    latest = getattr(session, "_latest_message", None)
    if not hasattr(session, "_latest_message"):
        latest = session.messages.order_by("-pk").first()
    # Names are display values only; the room identity is the immutable participant pair.
    peer = session.second if session.first_id == user.pk else session.first
    latest_context = rows[0] if rows else None
    own_tasks = [row for row in rows if row["mine"]]
    own_tasks.sort(key=lambda row: (row["due_at"] is None, str(row["due_at"] or "")))
    task = own_tasks[0] if own_tasks else latest_context
    identity = getattr(session, "_peer_identity", None)
    if identity is None:
        identity = peer_identities([peer.pk], side).get(peer.pk, {})
    title = (
        peer.get_full_name().strip()
        or identity.get("title")
        or (latest_context["title"] if latest_context else "대화 상대")
    )
    return {
        "id": f"session:{session.pk}",
        "kind": "session",
        "session_id": str(session.pk),
        "section": "active",
        "title": title,
        "subtitle": f"협업 {len(rows)}건" if rows else "",
        "image": identity["image"]
        if "image" in identity
        else (latest_context["image"] if latest_context else None),
        "company": side == "creator",
        "status": "OPEN",
        "stage": "대화",
        "stage_tone": "neutral",
        "result": "",
        "mine": bool(own_tasks),
        "due_at": task["due_at"] if task else None,
        "last_text": latest.text[:80]
        or ("파일을 보냈습니다" if latest.payload.get("files") else "")
        if latest
        else "대화를 시작해 보세요.",
        "last_at": latest.created_at if latest else session.created_at,
        "unread": session._unread_total
        if hasattr(session, "_unread_total")
        else unread_messages(user).filter(session=session).count(),
        "next_action": task["next_action"]
        if task
        else {"label": "대화 이어가기", "actor": "none", "key": "", "due_at": None},
        "pinned": False,
        "archived": member.archived,
        "context_count": len(rows),
        "task_count": len(own_tasks),
    }


def workspace(request, side):
    """Session pagination happens before context hydration; no client-side deduplication."""
    user, params = request.user, request.GET
    ensure(user, side)
    members = ChatSessionMember.objects.filter(user=user).filter(
        Q(session__first=user) | Q(session__second=user)
    )
    totals = {
        "mine": members.filter(archived=False).count(),
        "archived": members.filter(archived=True).count(),
    }
    if params.get("thread"):
        kind, _, key = params["thread"].partition(":")
        if kind != "session":
            raise ValidationError("대화 정보를 확인해 주세요.")
        session = get_session(user, key)
        member = members.get(session=session)
        return JsonResponse({"items": [summary(session, member, user, side)]})
    archived = params.get("archived") == "1"
    selected = members.filter(archived=archived)
    term = params.get("q", "").strip()[:120]
    if term:
        from .workspace_api import queries

        offer_query, inquiry_query = queries(user, side, {"q": term}, include_archived=True)
        selected = selected.filter(
            Q(session_id__in=offer_query.values("chat_session_id"))
            | Q(session_id__in=inquiry_query.values("chat_session_id"))
            | Q(session__messages__text__icontains=term)
        ).distinct()
    total = selected.count()
    unread = unread_messages(user).filter(session_id__in=selected.values("session_id")).count()
    counts = {"queue": total}
    if params.get("counts_only") == "1":
        return JsonResponse(
            {
                "counts": counts,
                "unread": unread,
                "tab_counts": totals,
                "attention_counts": {"mine": totals["mine"]},
            }
        )
    latest = Message.objects.filter(session_id=OuterRef("session_id")).order_by("-id")
    selected = selected.annotate(
        _activity=Coalesce(Subquery(latest.values("created_at")[:1]), F("session__created_at"))
    )
    salt = f"chat-sessions-v1:{user.pk}:{side}:{archived}:{term}"
    if params.get("cursor"):
        try:
            at, key = signing.loads(params["cursor"], salt=salt, max_age=900)
            selected = selected.filter(Q(_activity__lt=at) | Q(_activity=at, session_id__lt=key))
        except (signing.BadSignature, ValueError, TypeError):
            raise ValidationError("목록을 다시 불러와 주세요.") from None
    limit = min(max(int(params.get("limit", 20)), 1), 50)
    page = list(
        selected.select_related("session__first", "session__second").order_by(
            "-_activity", "-session_id"
        )[: limit + 1]
    )
    cursor = (
        signing.dumps(
            [page[limit - 1]._activity.isoformat(), str(page[limit - 1].session_id)], salt=salt
        )
        if len(page) > limit
        else None
    )
    from types import SimpleNamespace

    visible = page[:limit]
    grouped = grouped_contexts([row.session_id for row in visible], user, side)
    # One bounded query for previews and one for unread totals, regardless of peer count.
    latest_rows = (
        Message.objects.filter(session_id__in=[row.session_id for row in visible])
        .order_by("session_id", "-id")
        .distinct("session_id")
        .annotate(preview=Substr("text", 1, 80))
        .values("session_id", "preview", "created_at", "payload")
    )
    latest_map = {
        row["session_id"]: SimpleNamespace(
            text=row["preview"], created_at=row["created_at"], payload=row["payload"]
        )
        for row in latest_rows
    }
    unread_map = dict(
        unread_messages(user)
        .filter(session_id__in=[row.session_id for row in visible])
        .values("session_id")
        .annotate(total=Count("pk"))
        .values_list("session_id", "total")
    )
    identities = peer_identities(
        [
            row.session.second_id if row.session.first_id == user.pk else row.session.first_id
            for row in visible
        ],
        side,
    )
    items = []
    for row in visible:
        peer_id = row.session.second_id if row.session.first_id == user.pk else row.session.first_id
        row.session._peer_identity = identities.get(peer_id, {})
        row.session._latest_message = latest_map.get(row.session_id)
        row.session._unread_total = unread_map.get(row.session_id, 0)
        items.append(summary(row.session, row, user, side, grouped[row.session_id]))
    return JsonResponse(
        {
            "groups": {"queue": {"items": items, "count": total, "next_cursor": cursor}},
            "counts": counts,
            "unread": unread,
            "tab_counts": totals,
            "archive_supported": True,
        }
    )


def room_view(side):
    @surface_api(side)
    @require_GET
    def view(request, session_id):
        from . import rooms
        from .views import require_console_access

        require_console_access(request.user, side)
        session = get_session(request.user, session_id)
        after, before = int(request.GET.get("after", 0)), int(request.GET.get("before", 0))
        query = session.messages.select_related("reply_to")
        rows = (
            list(query.filter(pk__lt=before).order_by("-pk")[: rooms.ROOM_PAGE_SIZE])[::-1]
            if before
            else list(query.filter(pk__gt=after).order_by("pk")[: rooms.ROOM_CATCHUP_PAGE_SIZE])
            if after
            else list(query.order_by("-pk")[: rooms.ROOM_PAGE_SIZE])[::-1]
        )
        members = {row.user_id: row for row in session.members.all()}
        mine = members[request.user.pk]
        peer = members.get(
            session.second_id if session.first_id == request.user.pk else session.first_id
        )
        context_rows = contexts(session, request.user, side) if not after and not before else None
        peer_id = session.second_id if session.first_id == request.user.pk else session.first_id
        legacy_reads = RoomReadCursor.objects.filter(user_id=peer_id).filter(
            Q(offer_id__in=[row.offer_id for row in rows if row.offer_id])
            | Q(inquiry_id__in=[row.inquiry_id for row in rows if row.inquiry_id])
        )
        peer_cursors = {(row.offer_id, row.inquiry_id): row.last_read_id for row in legacy_reads}
        unread_ids = set(
            unread_messages(request.user)
            .filter(pk__in=[row.pk for row in rows])
            .values_list("pk", flat=True)
        )
        messages = []
        for row in rows:
            value = rooms.message_data(row, request.user)
            value["peer_read"] = row.pk <= max(
                peer.last_read_id if peer else 0,
                peer_cursors.get((row.offer_id, row.inquiry_id), 0),
            )
            value["unread"] = row.pk in unread_ids
            messages.append(value)
        result = {
            "messages": messages,
            "last_read": mine.last_read_id,
            "peer_last_read": peer.last_read_id if peer else 0,
            "has_more": bool(rows and not after and query.filter(pk__lt=rows[0].pk).exists()),
            "has_newer": bool(rows and after and query.filter(pk__gt=rows[-1].pk).exists()),
            "last_id": rows[-1].pk if rows else after,
            "unread": unread_messages(request.user).filter(session=session).count(),
            "open": True,
            "can_send": rooms.conversation_open(session),
            "send_block_reason": rooms.send_block_reason(session, side),
            "record_tools": True,
        }
        if context_rows is not None:
            result["contexts"] = context_rows
            result["identity"] = summary(session, mine, request.user, side, context_rows)
        return JsonResponse({"room": result})

    return view


def mutation_view(side, action):
    @surface_api(side)
    @require_POST
    @sensitive_post_parameters()
    @transaction.atomic
    def view(request, session_id):
        from . import rooms
        from .views import body, require_console_access

        require_console_access(request.user, side)
        session = get_session(request.user, session_id, lock=True)
        if action == "files":
            upload = request.FILES.get("file")
            if not upload:
                raise ValidationError("첨부할 파일을 선택해 주세요.")
            item = rooms.store_file(session, request.user, upload)
            return JsonResponse({"file": rooms.file_data(item)})
        data = body(request)
        if action == "read":
            target = min(
                max(int(data.get("last_read_id", 0)), 0),
                session.messages.order_by("-pk").values_list("pk", flat=True).first() or 0,
            )
            ChatSessionMember.objects.filter(
                session=session, user=request.user, last_read_id__lt=target
            ).update(last_read_id=target)
            for field, parents in (("offer", session.offers), ("inquiry", session.inquiries)):
                RoomReadCursor.objects.bulk_create(
                    [
                        RoomReadCursor(
                            **{field + "_id": key}, user=request.user, last_read_id=target
                        )
                        for key in parents.values_list("pk", flat=True)
                    ],
                    ignore_conflicts=True,
                )
                RoomReadCursor.objects.filter(
                    **{field + "__chat_session": session},
                    user=request.user,
                    last_read_id__lt=target,
                ).update(last_read_id=target)
            return JsonResponse(
                {
                    "last_read": ChatSessionMember.objects.get(
                        session=session, user=request.user
                    ).last_read_id
                }
            )
        text = str(data.get("text", "")).strip()
        key = data.get("client_key", "")
        if not isinstance(key, str) or not key or len(key) > 64 or len(text) > rooms.MESSAGE_LIMIT:
            raise ValidationError("메시지와 전송 키를 확인해 주세요.")
        existing = session.messages.filter(author=request.user, client_key=key).first()
        if existing:
            return JsonResponse({"message": rooms.message_data(existing, request.user)})
        files = rooms.attach_files(session, request.user, data.get("file_ids", []))
        if not text and not files:
            raise ValidationError("메시지나 첨부 자료를 입력해 주세요.")
        message, _ = rooms.post_message(
            session, request.user, side, text, key, files, data.get("reply_to")
        )
        return JsonResponse({"message": rooms.message_data(message, request.user)})

    return view


def file_view(side):
    @surface_api(side)
    @require_GET
    def view(request, session_id, file_id):
        from . import rooms
        from .views import require_console_access

        require_console_access(request.user, side)
        session = get_session(request.user, session_id)
        item = rooms.downloadable_file(session, request.user, file_id)
        response = HttpResponse(bytes(item.content), content_type=item.content_type)
        response["Content-Disposition"] = content_disposition_header(True, item.filename)
        response["X-Content-Type-Options"] = "nosniff"
        return response

    return view


def resolve_view(side):
    @surface_api(side)
    @require_GET
    def view(request):
        from .chat_records import parent_for
        from .views import require_console_access

        require_console_access(request.user, side)
        parent = parent_for(request, side, request.GET.get("thread", ""))
        session = attach(parent)
        return JsonResponse(
            {
                "session_id": str(session.pk) if session else None,
                "context_thread": f"{'offer' if isinstance(parent, MatchOffer) else 'inquiry'}:{parent.pk}",
            }
        )

    return view
