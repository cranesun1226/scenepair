"""탐색에서 시작하는 조건 미정 문의. 열기와 첫 전송을 분리한다."""

import json
import uuid
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_POST

from config.performance import JsonResponse
from creators.models import Channel, CreatorProfile
from creators.views import body

from . import rooms
from .api import surface_api
from .constants import APPLICATION_REVIEW_DAYS, MAX_BUSINESS_PROPOSALS_PER_DAY, PPL_TYPES
from .discovery import open_offer_q
from .models import (
    BusinessAccount,
    ChatPin,
    CompanyDirectoryEntry,
    InquiryThread,
    MatchOffer,
    Message,
    RoomReadCursor,
)
from .services import (
    channel_discoverable,
    channel_participating,
    log,
)
from .views import business_offer_access_q, get_offer, require_console_access


def active_q():
    return Q(status="OPEN") & (
        Q(replied_at__isnull=False) | Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())
    )


def visible(user, side, *, summary=False):
    relations = (
        ("advertiser__linked_business__user", "advertiser__logo", "channel")
        if summary
        else ("advertiser__linked_business__user", "advertiser__logo", "channel__user", "offer")
    )
    query = InquiryThread.objects.select_related(*relations)
    if summary:
        query = query.only(
            "id",
            "advertiser_id",
            "channel_id",
            "offer_id",
            "ppl_type",
            "reference_price",
            "status",
            "replied_at",
            "expires_at",
            "updated_at",
            "advertiser__id",
            "advertiser__name",
            "advertiser__website",
            "advertiser__logo__id",
            "advertiser__logo__version",
            "advertiser__linked_business_id",
            "advertiser__linked_business__id",
            "advertiser__linked_business__user_id",
            "advertiser__linked_business__status",
            "advertiser__linked_business__user__id",
            "advertiser__linked_business__user__is_active",
            "channel__id",
            "channel__youtube_id",
            "channel__metadata",
        )
    else:
        query = query.defer("advertiser__logo__content")
    return query.filter(
        **{"advertiser__linked_business__user" if side == "business" else "channel__user": user}
    )


def get_inquiry(request, inquiry_id, side, lock=False):
    query = visible(request.user, side)
    if lock:
        query = query.select_for_update(of=("self",))
    return query.get(pk=inquiry_id)


def thread_ref(thread):
    if isinstance(thread, MatchOffer):
        return {"kind": "offer", "id": str(thread.pk)}
    if thread.offer_id:
        return {"kind": "offer", "id": str(thread.offer_id)}
    return {"kind": "inquiry", "id": str(thread.pk)}


def target(request, side, data):
    from .advertiser_services import approved_business
    from .advertisers import visible_advertisers
    from .directory_services import ensure_business_advertiser
    from .views import require_verified_business

    channel = Channel.objects.select_related("user", "collaboration").get(pk=data.get("channel_id"))
    if side == "business":
        advertiser = ensure_business_advertiser(require_verified_business(request.user))
        if not channel_discoverable(channel):
            raise ValidationError("현재 문의를 받을 수 없는 채널입니다.")
    else:
        if channel.user_id != request.user.pk:
            raise Channel.DoesNotExist
        if channel.status != "CONNECTED" or not channel_participating(channel):
            raise ValidationError("연결된 채널의 협업 조건을 먼저 등록해 주세요.")
        advertiser_id = data.get("advertiser_id")
        advertiser = visible_advertisers(entry_ids=[advertiser_id]).get(pk=advertiser_id)
        if advertiser.linked_business_id and not approved_business(advertiser):
            raise ValidationError("기업 정보를 확인 중입니다.")
    if advertiser.linked_business_id and advertiser.linked_business.user_id == channel.user_id:
        raise ValidationError("본인에게 문의할 수 없습니다.")
    code = str(data.get("ppl_type") or "")
    if code and code not in PPL_TYPES:
        raise ValidationError("PPL 유형을 확인해 주세요.")
    price = channel.collaboration.prices.filter(ppl_type=code).first() if code else None
    if code and not price:
        raise ValidationError("채널에서 제공하는 PPL 유형을 선택해 주세요.")
    return advertiser, channel, code, price.amount if price else None


def existing_thread(advertiser, channel, user, side):
    offers = MatchOffer.objects.filter(open_offer_q(), advertiser=advertiser, channel=channel)
    offers = (
        offers.filter(business_offer_access_q())
        if side == "business"
        else offers.exclude(status="DRAFT")
    )
    return (
        offers.first()
        or InquiryThread.objects.filter(active_q(), advertiser=advertiser, channel=channel).first()
    )


def context_data(advertiser, channel, code, price, side="creator"):
    from .advertiser_services import approved_business
    from .advertisers import logo_url

    return {
        "advertiser_id": str(advertiser.pk),
        "company_name": advertiser.name,
        "company_account_linked": bool(advertiser.linked_business_id),
        "company_delivery_available": bool(approved_business(advertiser)),
        "company_website": advertiser.website,
        "company_logo_url": logo_url(advertiser, side),
        "channel_thumbnail": channel.metadata.get("thumbnail"),
        "channel_id": str(channel.pk),
        "channel_title": channel.metadata.get("title", "채널"),
        "channel_youtube_id": channel.youtube_id,
        "ppl_type": code or None,
        "ppl_type_label": PPL_TYPES[code]["label"] if code else None,
        "reference_price": price,
    }


def inquiry_data(inquiry, user):
    if hasattr(inquiry, "_unread"):
        summary = {
            "unread": inquiry._unread,
            "last_text": (inquiry._last_text[:80] or "파일을 보냈습니다")
            if inquiry._last_text is not None
            else "",
            "last_at": inquiry._last_at,
        }
    else:
        last = inquiry.messages.order_by("-id").first()
        summary = {
            "unread": rooms.unread_count(inquiry, user),
            "last_text": (last.text[:80] or "파일을 보냈습니다") if last else "",
            "last_at": last.created_at if last else None,
        }
    return {
        "id": str(inquiry.pk),
        **context_data(
            inquiry.advertiser,
            inquiry.channel,
            inquiry.ppl_type,
            inquiry.reference_price,
            "business"
            if inquiry.advertiser.linked_business
            and inquiry.advertiser.linked_business.user_id == user.pk
            else "creator",
        ),
        "status": inquiry.status,
        "record_tools": True,
        "open": rooms.room_open(inquiry),
        "replied": inquiry.replied_at is not None,
        "expires_at": inquiry.expires_at,
        "updated_at": inquiry.updated_at,
        "thread": thread_ref(inquiry),
        "room": summary,
    }


def resolve_view(side):
    @surface_api(side)
    @require_GET
    def view(request):
        require_console_access(request.user, side)
        advertiser, channel, code, price = target(request, side, request.GET)
        existing = existing_thread(advertiser, channel, request.user, side)
        return JsonResponse(
            {
                "thread": thread_ref(existing) if existing else None,
                "context": context_data(advertiser, channel, code, price, side),
            }
        )

    return view


def list_view(side):
    @surface_api(side)
    @require_GET
    def view(request):
        require_console_access(request.user, side)
        latest = Message.objects.filter(inquiry=OuterRef("pk")).order_by("-id")
        cursor = RoomReadCursor.objects.filter(
            inquiry=OuterRef("inquiry_id"), user=request.user
        ).values("last_read_id")[:1]
        unread = (
            Message.objects.filter(inquiry=OuterRef("pk"), id__gt=Coalesce(Subquery(cursor), 0))
            .exclude(author=request.user)
            .order_by()
            .values("inquiry_id")
            .annotate(n=Count("pk"))
            .values("n")
        )
        query = (
            visible(request.user, side, summary=True)
            .exclude(status="LINKED")
            .annotate(
                _last_text=Subquery(latest.values("text")[:1]),
                _last_at=Subquery(latest.values("created_at")[:1]),
                _unread=Coalesce(Subquery(unread), 0),
            )
        )
        return JsonResponse(
            {
                "inquiries": [
                    inquiry_data(item, request.user) for item in query.order_by("-updated_at")
                ]
            }
        )

    return view


def clean_message(data):
    text = str(data.get("text", "")).strip()
    key = str(data.get("client_key", ""))
    try:
        uuid.UUID(key)
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("메시지 전송 키를 확인해 주세요.") from None
    if len(text) > rooms.MESSAGE_LIMIT or (not text and not data.get("file_ids")):
        raise ValidationError("메시지를 1~3000자로 입력해 주세요.")
    return text, key


def start_view(side):
    @surface_api(side)
    @require_POST
    @sensitive_post_parameters()
    @transaction.atomic
    def view(request):
        require_console_access(request.user, side)
        data = body(request)
        text, key = clean_message(data)
        if not text or data.get("file_ids"):
            raise ValidationError("첫 문의는 메시지로 시작해 주세요.")
        advertiser, channel, code, price = target(request, side, data)
        if side == "creator":
            CreatorProfile.objects.select_for_update().get(user=request.user)
        # 양쪽의 동시 첫 전송과 조건 전환이 같은 기업 잠금을 사용한다.
        CompanyDirectoryEntry.objects.select_for_update().get(pk=advertiser.pk)
        # 종료·만료·협업 전환 뒤 도착한 재시도도 최초 메시지로 응답한다.
        contexts = InquiryThread.objects.filter(advertiser=advertiser, channel=channel)
        duplicate = (
            Message.objects.filter(author=request.user, client_key=key)
            .filter(
                Q(inquiry__in=contexts)
                | Q(offer_id__in=contexts.exclude(offer=None).values("offer_id"))
            )
            .select_related("inquiry", "offer")
            .first()
        )
        if duplicate:
            parent = (
                duplicate.inquiry
                if duplicate.inquiry_id
                else get_offer(request, duplicate.offer_id, side)
            )
            return JsonResponse(
                {
                    "thread": thread_ref(parent),
                    "message": rooms.message_data(duplicate, request.user),
                }
            )
        existing = existing_thread(advertiser, channel, request.user, side)
        if existing:
            if isinstance(existing, InquiryThread):
                existing = InquiryThread.objects.select_for_update().get(pk=existing.pk)
            else:
                existing = get_offer(request, existing.pk, side, lock=True)
            message, created = rooms.post_message(existing, request.user, side, text, key)
            return JsonResponse(
                {
                    "thread": thread_ref(existing),
                    "message": rooms.message_data(message, request.user),
                },
                status=201 if created else 200,
            )
        # 만료된 문의는 기록을 유지하고 새 문의가 유일한 OPEN 행이 되게 한다.
        if side == "business":
            from billing.access import require_access

            require_access(advertiser.linked_business, channel.pk)
        InquiryThread.objects.filter(advertiser=advertiser, channel=channel, status="OPEN").update(
            status="CLOSED"
        )
        if (
            InquiryThread.objects.filter(
                started_by=request.user, created_at__gt=timezone.now() - timedelta(days=1)
            ).count()
            >= MAX_BUSINESS_PROPOSALS_PER_DAY
        ):
            raise ValidationError("오늘 새 문의를 시작할 수 있는 횟수를 초과했습니다.")
        inquiry = InquiryThread.objects.create(
            advertiser=advertiser,
            channel=channel,
            started_by=request.user,
            ppl_type=code,
            reference_price=price,
            expires_at=timezone.now() + timedelta(days=APPLICATION_REVIEW_DAYS)
            if advertiser.linked_business_id
            else None,
        )
        message, _ = rooms.post_message(inquiry, request.user, side, text, key)
        log(request.user, "탐색 문의 시작")
        return JsonResponse(
            {"thread": thread_ref(inquiry), "message": rooms.message_data(message, request.user)},
            status=201,
        )

    return view


def room_data(inquiry, user, side, after=0, before=0):
    if inquiry.offer_id:
        return None
    query = inquiry.messages.select_related("reply_to")
    if before:
        rows = list(query.filter(id__lt=before).order_by("-id")[: rooms.ROOM_PAGE_SIZE])[::-1]
    elif after:
        rows = list(query.filter(id__gt=after).order_by("id")[: rooms.ROOM_CATCHUP_PAGE_SIZE])
    else:
        rows = list(query.order_by("-id")[: rooms.ROOM_PAGE_SIZE])[::-1]
    cursors = {cursor.user_id: cursor.last_read_id for cursor in inquiry.read_cursors.all()}
    peer_id = (
        inquiry.channel.user_id
        if side == "business"
        else inquiry.advertiser.linked_business.user_id
        if inquiry.advertiser.linked_business
        else None
    )
    reason = rooms.send_block_reason(inquiry, side)
    from .chat_archive import archived

    return {
        "personal_archive": True,
        "archived": archived(inquiry, user, side),
        "record_tools": True,
        "open": rooms.room_open(inquiry),
        "can_send": not reason,
        "send_block_reason": reason,
        "messages": [rooms.message_data(item, user) for item in rows],
        "last_read": cursors.get(user.pk, 0),
        "peer_last_read": cursors.get(peer_id, 0),
        "last_id": query.order_by("-id").values_list("id", flat=True).first() or 0,
        "has_more": bool(not after and rows and query.filter(id__lt=rows[0].pk).exists()),
        "unread": rooms.unread_count(inquiry, user),
    }


def room_view(side):
    @surface_api(side)
    @require_GET
    def view(request, inquiry_id):
        require_console_access(request.user, side)
        inquiry = get_inquiry(request, inquiry_id, side)
        return JsonResponse(
            {
                "inquiry": inquiry_data(inquiry, request.user),
                "thread": thread_ref(inquiry),
                "room": room_data(
                    inquiry,
                    request.user,
                    side,
                    max(0, int(request.GET.get("after", 0))),
                    max(0, int(request.GET.get("before", 0))),
                ),
            }
        )

    return view


def mutation_view(side, action):
    @surface_api(side)
    @require_POST
    @sensitive_post_parameters()
    def view(request, inquiry_id):
        prepared = None
        if action == "files":
            require_console_access(request.user, side)
            get_inquiry(request, inquiry_id, side)
            prepared = rooms.prepare_file(request.FILES.get("file"))
        return mutate(request, inquiry_id, prepared)

    @transaction.atomic
    def mutate(request, inquiry_id, prepared):
        require_console_access(request.user, side)
        inquiry = get_inquiry(request, inquiry_id, side, lock=True)
        parent = (
            get_offer(request, inquiry.offer_id, side, lock=True) if inquiry.offer_id else inquiry
        )
        if action == "files":
            if rooms.send_block_reason(parent, side):
                raise ValidationError(rooms.send_block_reason(parent, side))
            return JsonResponse(
                {
                    "file": rooms.file_data(
                        rooms.store_prepared_file(parent, request.user, prepared)
                    )
                },
                status=201,
            )
        data = body(request)
        if action == "read":
            rooms.mark_read(parent, request.user, data.get("last_read_id", 0))
            return JsonResponse({"ok": True})
        if action == "close":
            if inquiry.offer_id:
                raise ValidationError("연결된 협업에서 대화를 관리해 주세요.")
            inquiry.status = "CLOSED"
            inquiry.save(update_fields=["status", "updated_at"])
            return JsonResponse({"ok": True})
        text, key = clean_message(data)
        existing = parent.messages.filter(author=request.user, client_key=key).first()
        if existing:
            return JsonResponse(
                {
                    "message": rooms.message_data(existing, request.user),
                    "thread": thread_ref(inquiry),
                }
            )
        files = rooms.attach_files(parent, request.user, data.get("file_ids", []))
        message, created = rooms.post_message(
            parent, request.user, side, text, key, files, data.get("reply_to")
        )
        return JsonResponse(
            {"message": rooms.message_data(message, request.user), "thread": thread_ref(inquiry)},
            status=201 if created else 200,
        )

    return view


def file_view(side):
    @surface_api(side)
    @require_GET
    def view(request, inquiry_id, file_id):
        require_console_access(request.user, side)
        inquiry = get_inquiry(request, inquiry_id, side)
        parent = get_offer(request, inquiry.offer_id, side) if inquiry.offer_id else inquiry
        item = rooms.downloadable_file(parent, request.user, file_id)
        response = HttpResponse(bytes(item.content), content_type=item.content_type)
        response["Content-Disposition"] = content_disposition_header(True, item.filename)
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "sandbox"
        return response

    return view


def link_inquiry(inquiry, offer):
    """원래 메시지 ID·시각을 보존하며 문의를 협업에 연결한다. 상위 트랜잭션 필수."""
    if inquiry.advertiser_id != offer.advertiser_id or inquiry.channel_id != offer.channel_id:
        raise ValidationError("문의와 협업의 상대방이 일치하지 않습니다.")
    if inquiry.offer_id:
        if inquiry.offer_id != offer.pk:
            raise ValidationError("이미 다른 협업에 연결된 문의입니다.")
        return
    inquiry.messages.update(offer=offer, inquiry=None)
    inquiry.files.update(offer=offer, inquiry=None)
    for cursor in inquiry.read_cursors.all():
        other, _ = RoomReadCursor.objects.get_or_create(offer=offer, user_id=cursor.user_id)
        RoomReadCursor.objects.filter(pk=other.pk).update(
            last_read_id=max(other.last_read_id, cursor.last_read_id)
        )
        cursor.delete()
    for pin in inquiry.chat_pins.all():
        ChatPin.objects.get_or_create(user_id=pin.user_id, offer=offer)
        pin.delete()
    inquiry.offer = offer
    inquiry.status = "LINKED"
    inquiry.save(update_fields=["offer", "status", "updated_at"])


def convert_view(side):
    @surface_api(side)
    @require_POST
    @sensitive_post_parameters()
    @transaction.atomic
    def view(request, inquiry_id):
        from . import advertisers, views

        require_console_access(request.user, side)
        candidate = get_inquiry(request, inquiry_id, side)
        if side == "creator":
            CreatorProfile.objects.select_for_update().get(user=request.user)
        else:
            BusinessAccount.objects.select_for_update().get(user=request.user)
        CompanyDirectoryEntry.objects.select_for_update().get(pk=candidate.advertiser_id)
        inquiry = get_inquiry(request, inquiry_id, side, lock=True)
        if inquiry.offer_id:
            return JsonResponse({"thread": thread_ref(get_offer(request, inquiry.offer_id, side))})
        if not rooms.room_open(inquiry):
            raise ValidationError("진행 중인 문의에서 조건을 정리해 주세요.")
        data = body(request)
        request._body = json.dumps({**data, "channel_id": str(inquiry.channel_id)}).encode()
        response = (
            views.propose_creator(request)
            if side == "business"
            else advertisers.pitch_view(request, inquiry.advertiser_id)
        )
        if response.status_code >= 400:
            return response
        offer = MatchOffer.objects.get(pk=json.loads(response.content)["offer"]["id"])
        link_inquiry(inquiry, offer)
        return JsonResponse({"thread": thread_ref(offer)})

    return view


def directory_contacts(request, side, *, channel_ids=None, advertiser_ids=None):
    inquiries = visible(request.user, side).filter(active_q()).order_by("-updated_at")
    offers = MatchOffer.objects.filter(open_offer_q()).order_by("-updated_at")
    if side == "business":
        offers = offers.filter(advertiser__linked_business__user=request.user).filter(
            business_offer_access_q()
        )
    else:
        offers = offers.filter(channel__user=request.user).exclude(status="DRAFT")
        if request.GET.get("channel_id"):
            channel = Channel.objects.get(pk=request.GET["channel_id"], user=request.user)
            inquiries, offers = inquiries.filter(channel=channel), offers.filter(channel=channel)
    if channel_ids is not None:
        inquiries, offers = (
            inquiries.filter(channel_id__in=channel_ids),
            offers.filter(channel_id__in=channel_ids),
        )
    if advertiser_ids is not None:
        inquiries, offers = (
            inquiries.filter(advertiser_id__in=advertiser_ids),
            offers.filter(advertiser_id__in=advertiser_ids),
        )
    result = {}
    for thread in inquiries:
        result.setdefault(
            str(thread.channel_id if side == "business" else thread.advertiser_id),
            thread_ref(thread),
        )
    for thread in offers:
        result[str(thread.channel_id if side == "business" else thread.advertiser_id)] = thread_ref(
            thread
        )
    return result


def link_open_inquiry(offer):
    inquiry = (
        InquiryThread.objects.select_for_update()
        .filter(active_q(), advertiser=offer.advertiser, channel=offer.channel)
        .first()
    )
    if inquiry:
        link_inquiry(inquiry, offer)
