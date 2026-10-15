"""협업 대화방의 메시지 기록과 진행 단계 전이를 한 곳에서 검증·처리한다."""

import os
import re
import unicodedata
import uuid
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .collaboration_state import is_closed_offer
from .constants import MAX_MESSAGES_PER_MINUTE
from .models import (
    Brief,
    ChatArchive,
    ChatSession,
    ChatSessionMember,
    InquiryThread,
    MatchOffer,
    Message,
    Publication,
    QuickPhrase,
    ReviewComment,
    RoomFile,
    RoomReadCursor,
    SchedulePlan,
    Settlement,
    Submission,
)
from .services import notify
from .workspace import SCHEDULE_FIELDS, current_schedule_plans

CHAT_STATUSES = {"INTERESTED", "SELECTED", "CONFIRMED"}
PRE_CHAT_STATUSES = {"APPLIED", "SENT", "COUNTER"}
MESSAGE_LIMIT = 3000
LIVE_CHECKS = {"paid_promotion", "description_tag", "pinned_comment", "link_works"}
COMMENT_KINDS = {choice for choice, _ in ReviewComment.Kind.choices}
FILE_LIMIT = 10 * 1024 * 1024
FILE_EXTENSIONS = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".txt",
    ".hwp",
    ".docx",
    ".pptx",
    ".xlsx",
    ".zip",
}
OFFICE_EXTENSIONS = {".docx", ".pptx", ".xlsx", ".zip"}
PHRASE_LIMIT = 10
YOUTUBE_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
PHONE_NUMBER = re.compile(
    r"(?<!\d)(?:01[016789]|\+82[\s.-]?1[016789])[\s.-]?\d{3,4}[\s.-]?\d{4}(?!\d)"
)
MESSENGER_CONTACT = re.compile(
    r"(?:카톡|카카오톡|텔레그램|라인)\s*(?:아이디|id)|(?:https?://)?(?:open\.kakao\.com|t\.me|line\.me)/",
    re.I,
)
OFF_PLATFORM_KEYWORDS = ("카톡 아이디", "카카오톡 아이디", "텔레그램 아이디", "라인 아이디")
OFF_PLATFORM_LATIN = ("telegram", "kakaotalk")


def contains_off_platform_contact(text):
    """휴대폰 번호·외부 메신저 아이디 공유 시도를 찾는다.

    대화 메시지에만 적용한다. 제작 가이드의 발송 연락처 같은 정당한
    안내는 막지 않고, 연락이 필요하면 연락처 공유 승인을 쓰도록 안내한다.
    """
    text = unicodedata.normalize("NFKC", text or "")
    if PHONE_NUMBER.search(text) or MESSENGER_CONTACT.search(text):
        return True
    if any(keyword in (text or "") for keyword in OFF_PLATFORM_KEYWORDS):
        return True
    lowered = (text or "").lower()
    return any(keyword in lowered for keyword in OFF_PLATFORM_LATIN)


def room_parent(offer):
    if isinstance(offer, ChatSession):
        return {"session": offer}
    return {"inquiry" if isinstance(offer, InquiryThread) else "offer": offer}


def message_parent(parent):
    if isinstance(parent, ChatSession):
        return {"session": parent}
    from .chat_sessions import attach

    return {**room_parent(parent), "session": attach(parent)}


def room_open(offer):
    if isinstance(offer, InquiryThread):
        return offer.status == "OPEN" and (
            offer.replied_at is not None
            or offer.expires_at is None
            or offer.expires_at > timezone.now()
        )
    return not is_closed_offer(offer) and offer.status in CHAT_STATUSES | PRE_CHAT_STATUSES


def conversation_open(offer):
    """업무 종료는 유지하고, 명시적 중단 없는 정상 지급 완료에만 후속 대화를 허용한다."""
    if isinstance(offer, ChatSession):
        return offer.first.is_active and offer.second.is_active
    if room_open(offer):
        return True
    if isinstance(offer, InquiryThread):
        return False
    from .advertiser_services import approved_business

    settlement = getattr(offer, "settlement", None)
    return bool(
        offer.status == "CONFIRMED"
        and offer.progress == "SETTLED"
        and offer.closed_at is None
        and settlement
        and settlement.status == "CONFIRMED"
        and settlement.confirmed_at
        and approved_business(offer.advertiser)
    )


def send_block_reason(offer, side):
    """입력창 안내와 실제 발신 검증이 같은 규칙을 사용한다."""
    if isinstance(offer, ChatSession):
        return "" if conversation_open(offer) else "현재 대화를 보낼 수 없습니다."
    if not conversation_open(offer):
        return "종료된 협업입니다. 대화 내용은 기록으로 보관됩니다."
    if isinstance(offer, InquiryThread):
        if (
            offer.replied_at is None
            and offer.messages.filter(kind=Message.Kind.TEXT, side=side).exists()
        ):
            return "상대방이 답장하면 대화를 이어갈 수 있습니다."
        return ""
    if offer.status in PRE_CHAT_STATUSES and offer.source != "CREATOR_PITCHED":
        peer = "creator" if side == "business" else "business"
        if (
            offer.messages.filter(kind=Message.Kind.TEXT, side=side).exists()
            and not offer.messages.filter(kind=Message.Kind.TEXT, side=peer).exists()
        ):
            return "상대방이 답장하면 대화를 이어갈 수 있습니다."
    return ""


def counterparts(offer):
    if isinstance(offer, ChatSession):
        from .models import BusinessAccount

        return [
            (
                member,
                "business" if BusinessAccount.objects.filter(user=member).exists() else "creator",
            )
            for member in (offer.first, offer.second)
        ]
    business = offer.advertiser.linked_business
    result = [(offer.channel.user, "creator")]
    if business and business.verified and business.user.is_active:
        result.append((business.user, "business"))
    return result


def notify_room(offer, exclude=None, text="협업 대화에 새 소식이 있습니다."):
    for user, surface in counterparts(offer):
        if exclude is not None and user.pk == exclude.pk:
            continue
        notify(
            user,
            surface,
            text,
            target=f"{'session' if isinstance(offer, ChatSession) else 'inquiry' if isinstance(offer, InquiryThread) else 'offer'}:{offer.pk}",
        )


def post_message(offer, author, side, text, client_key="", files=None, reply_to=None):
    """메시지를 저장하고 상대방에게 알린다. client_key로 재시도 중복을 막는다."""
    files = files or []
    if client_key:
        existing = Message.objects.filter(
            **room_parent(offer), author=author, client_key=client_key
        ).first()
        if existing:
            return existing, False
    if contains_off_platform_contact(text):
        raise ValidationError(
            "연락처·외부 메신저 공유는 대화에 직접 남길 수 없습니다. "
            "연락처 공유 승인을 이용해 주세요."
        )
    # 재시도 중복은 위에서 걸러지므로 새로 쓰는 메시지만 분당 상한을 센다.
    minute_ago = timezone.now() - timedelta(minutes=1)
    if (
        Message.objects.filter(
            **room_parent(offer), author=author, created_at__gt=minute_ago
        ).count()
        >= MAX_MESSAGES_PER_MINUTE
    ):
        raise ValidationError("메시지를 잠시 후 다시 보내 주세요.")
    blocked = send_block_reason(offer, side)
    if blocked:
        raise ValidationError(blocked)
    reply = None
    if reply_to is not None:
        from .chat_records import position

        try:
            reply = offer.messages.get(pk=position(reply_to), kind=Message.Kind.TEXT)
        except Message.DoesNotExist:
            raise ValidationError("같은 대화의 일반 메시지만 인용할 수 있습니다.") from None
    payload = {"files": [file_data(item) for item in files]} if files else {}
    try:
        # 세이브포인트로 제한해 상위 원자 블록 안에서도 중복 재시도를 안전하게 되돌린다.
        with transaction.atomic():
            message = Message.objects.create(
                **message_parent(offer),
                author=author,
                side=side,
                kind=Message.Kind.TEXT,
                text=text,
                payload=payload,
                reply_to=reply,
                client_key=client_key,
            )
    except IntegrityError:
        if not client_key:
            raise
        return (
            Message.objects.get(**room_parent(offer), author=author, client_key=client_key),
            False,
        )
    if files:
        # 아직 다른 메시지에 붙지 않은 파일만 연결한다.
        attached = RoomFile.objects.filter(
            pk__in=[item.pk for item in files], message__isnull=True
        ).update(message=message)
        if attached != len(files):
            raise ValidationError("이미 사용한 첨부 자료가 있습니다.")
    if isinstance(offer, InquiryThread):
        if author.pk != offer.started_by_id and offer.replied_at is None:
            offer.replied_at = timezone.now()
        offer.save(update_fields=["replied_at", "updated_at"])
    elif not isinstance(offer, ChatSession) and side == "business" and offer.responded_at is None:
        offer.responded_at = timezone.now()
        offer.save(update_fields=["responded_at", "updated_at"])
    if message.session_id:
        ChatSessionMember.objects.filter(session_id=message.session_id).exclude(user=author).update(
            archived=False
        )
    if not isinstance(offer, ChatSession):
        ChatArchive.objects.filter(**room_parent(offer)).exclude(user=author, surface=side).delete()
    notify_room(offer, exclude=author, text="협업 대화에 새 메시지가 도착했습니다.")
    return message, True


def clean_filename(name):
    """경로·제어문자를 제거한 안전한 표시용 파일명."""
    cleaned = re.sub(r"[^\w.\-() ]", "_", os.path.basename(str(name or ""))).strip(" .")
    return cleaned[:120] or "첨부자료"


def prepare_file(upload):
    """파일 읽기·형식 검사는 대화방 잠금을 잡기 전에 끝낸다."""
    if not upload or not upload.size or upload.size > FILE_LIMIT:
        raise ValidationError("10MB 이하의 파일을 첨부해 주세요.")
    filename = clean_filename(upload.name)
    extension = "." + filename.rsplit(".", 1)[1].lower() if "." in filename else ""
    if extension not in FILE_EXTENSIONS:
        raise ValidationError("PDF·이미지·문서·압축 파일만 첨부할 수 있습니다.")
    content = upload.read()
    if content.startswith(b"%PDF-") and extension == ".pdf":
        content_type = "application/pdf"
    elif content.startswith(b"\x89PNG\r\n\x1a\n") and extension == ".png":
        content_type = "image/png"
    elif content.startswith(b"\xff\xd8\xff") and extension in [".jpg", ".jpeg"]:
        content_type = "image/jpeg"
    elif content.startswith(b"PK\x03\x04") and extension in OFFICE_EXTENSIONS:
        content_type = "application/zip"
    elif content.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1") and extension == ".hwp":
        content_type = "application/x-hwp"
    elif extension == ".txt":
        try:
            content.decode("utf-8")
        except UnicodeDecodeError:
            raise ValidationError("텍스트 파일 내용을 확인해 주세요.") from None
        content_type = "text/plain; charset=utf-8"
    else:
        raise ValidationError("파일 내용이 확장자와 일치하지 않습니다.")
    return {
        "filename": filename,
        "content_type": content_type,
        "content": content,
        "size": len(content),
    }


def store_file(offer, user, upload):
    return store_prepared_file(offer, user, prepare_file(upload))


def store_prepared_file(offer, user, prepared):
    if not conversation_open(offer):
        raise ValidationError("대화를 남길 수 있는 협업이 아닙니다.")
    if offer.files.count() >= 100:
        raise ValidationError("협업방당 첨부 자료는 100개까지 보관합니다.")
    return RoomFile.objects.create(
        **message_parent(offer),
        uploader=user,
        **prepared,
    )


def file_data(item):
    return {"id": str(item.pk), "filename": item.filename, "size": item.size}


def downloadable_file(offer, user, file_id):
    """참여 권한을 확인한 방에서 전송 전 첨부는 작성자에게만 공개한다."""
    return offer.files.filter(Q(uploader=user) | Q(message__isnull=False)).get(pk=file_id)


def attach_files(offer, user, file_ids):
    """메시지에 붙일 내 업로드를 확인한다. 다른 사람·이미 사용한 파일은 안 된다."""
    ids = []
    for value in file_ids or []:
        try:
            ids.append(uuid.UUID(str(value)))
        except (ValueError, AttributeError, TypeError):
            raise ValidationError("첨부 정보를 확인해 주세요.") from None
    if not ids:
        return []
    if len(set(ids)) > 5:
        raise ValidationError("메시지당 파일은 5개까지 첨부할 수 있습니다.")
    files = list(RoomFile.objects.filter(**room_parent(offer), pk__in=set(ids)))
    if len(files) != len(set(ids)) or any(
        item.uploader_id != user.pk or item.message_id for item in files
    ):
        raise ValidationError("첨부할 수 없는 파일이 포함되어 있습니다.")
    return files


def record(offer, text, payload=None):
    """수정·확인 같은 진행 이력을 시스템 메시지로 남긴다."""
    message = Message.objects.create(
        **message_parent(offer),
        side="operator",
        kind=Message.Kind.SYSTEM,
        text=text,
        payload=payload or {},
    )
    notify_room(offer, text=text)
    return message


def card(offer, author, side, card_type, text, payload=None):
    """가이드·제출물·승인처럼 액션이 붙는 카드를 대화에 남긴다."""
    message = Message.objects.create(
        **message_parent(offer),
        author=author,
        side=side,
        kind=Message.Kind.CARD,
        text=text,
        payload={"card": card_type, **(payload or {})},
    )
    notify_room(offer, exclude=author, text=text)
    return message


def parse_schedule_datetimes(data):
    """일정안의 단계별 기한 문자열을 자각 시각으로 바꾼다."""
    dates = {}
    for field in SCHEDULE_FIELDS:
        raw = data.get(field)
        if raw in (None, ""):
            dates[field] = None
            continue
        parsed = parse_datetime(str(raw))
        if parsed is None:
            raise ValidationError("일정 형식을 확인해 주세요.")
        if timezone.is_naive(parsed):
            # datetime-local 입력에는 시간대가 없어 서비스 기준 시간대로 해석한다.
            parsed = timezone.make_aware(parsed, timezone.get_default_timezone())
        dates[field] = parsed
    return dates


def validate_schedule_plan(offer, dates, note):
    """운영 화면과 사용자 API가 공유하는 일정안 검증."""
    picked = [dates[field] for field in SCHEDULE_FIELDS if dates.get(field)]
    if not picked:
        raise ValidationError("적어도 하나의 단계 기한을 입력해 주세요.")
    if picked != sorted(picked):
        raise ValidationError("단계별 기한을 진행 순서대로 입력해 주세요.")
    if current_schedule_plans(offer).exists() and not str(note or "").strip():
        raise ValidationError("일정 변경 사유를 입력해 주세요.")


def propose_schedule_plan(offer, user, side, data):
    """광고주·인플루언서가 협업 일정안 새 버전을 제안한다."""
    note = str(data.get("note", "")).strip()
    if len(note) > 300:
        raise ValidationError("변경 사유는 300자 이하로 입력해 주세요.")
    dates = parse_schedule_datetimes(data)
    validate_schedule_plan(offer, dates, note)
    last = offer.schedule_plans.order_by("-version").first()
    # New clients bind a draft to the observed plan; older clients retain their contract.
    if "base_version" in data:
        current = current_schedule_plans(offer).order_by("-version").first()
        raw_version = data["base_version"]
        if type(raw_version) is int and raw_version >= 0:
            base_version = raw_version
        elif (
            isinstance(raw_version, str)
            and len(raw_version) <= 10
            and raw_version.isascii()
            and raw_version.isdigit()
        ):
            base_version = int(raw_version)
        else:
            raise ValidationError("일정안 버전을 확인해 주세요.")
        if base_version != (current.version if current else 0):
            raise ValidationError("최신 일정안을 다시 확인해 주세요.")
    try:
        with transaction.atomic():
            plan = SchedulePlan.objects.create(
                offer=offer,
                version=(last.version + 1 if last else 1),
                note=note,
                proposed_by=user,
                **dates,
            )
    except IntegrityError:
        raise ValidationError("일정안을 다시 제안해 주세요.") from None
    who = "광고주" if side == "business" else "인플루언서"
    record(
        offer,
        f"{who}가 협업 일정안 v{plan.version}을 제안했습니다. 양측 확인 후 기한이 확정됩니다.",
    )
    return plan


def http_url(value):
    """공개 링크는 http/https만 허용해 렌더링 시 스킴 주입을 막는다."""
    url = value.strip()
    if len(url) > 2000 or urlsplit(url).scheme not in ["http", "https"]:
        raise ValidationError("http(s) 링크를 입력해 주세요.")
    return url


def youtube_video_id(url):
    """YouTube 공개 링크에서 영상 ID를 추출한다. 인식하지 못하면 빈 문자열."""
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    candidate = ""
    if host == "youtu.be":
        candidate = parsed.path.strip("/").split("/")[0]
    elif host == "youtube.com" or host.endswith(".youtube.com"):
        if parsed.path == "/watch":
            candidate = parse_qs(parsed.query).get("v", [""])[0]
        else:
            parts = parsed.path.strip("/").split("/")
            if len(parts) > 1 and parts[0] in ["shorts", "live", "embed", "v"]:
                candidate = parts[1]
    return candidate if YOUTUBE_VIDEO_ID.fullmatch(candidate) else ""


def save_phrase(user, surface, text):
    """자주 쓰는 문구를 저장한다. 표면·사용자별 10개까지."""
    text = text.strip()
    if not text or len(text) > 200:
        raise ValidationError("문구는 1~200자로 입력해 주세요.")
    if QuickPhrase.objects.filter(user=user, surface=surface).count() >= PHRASE_LIMIT:
        raise ValidationError(f"자주 쓰는 문구는 {PHRASE_LIMIT}개까지 저장합니다.")
    phrase, _ = QuickPhrase.objects.get_or_create(user=user, surface=surface, text=text)
    return phrase


def set_progress(offer, progress):
    if offer.progress != progress:
        offer.progress = progress
        offer.save(update_fields=["progress", "updated_at"])


def latest_brief(offer):
    if hasattr(offer, "_room_latest_brief"):
        return offer._room_latest_brief
    cached = getattr(offer, "_prefetched_objects_cache", {}).get("briefs")
    if cached is not None:
        return max(cached, key=lambda brief: brief.version, default=None)
    return offer.briefs.order_by("-version").first()


def share_brief(offer, user, side, data):
    """광고주·운영자가 제작 가이드 새 버전을 전달한다."""
    from .advertiser_services import require_collaboration_member

    require_collaboration_member(offer)
    if offer.progress in [
        MatchOffer.Progress.SCHEDULED,
        MatchOffer.Progress.LIVE,
        MatchOffer.Progress.SETTLED,
    ]:
        raise ValidationError("공개 단계 이후에는 가이드를 변경할 수 없습니다.")
    fields = {}
    for key in ["key_points", "required", "forbidden", "notes"]:
        value = str(data.get(key, "")).strip()
        if len(value) > MESSAGE_LIMIT:
            raise ValidationError("가이드 항목은 3000자 이하로 입력해 주세요.")
        fields[key] = value
    if not any(fields.values()):
        raise ValidationError("전달할 가이드 내용을 입력해 주세요.")
    previous = latest_brief(offer)
    version = (previous.version if previous else 0) + 1
    brief = Brief.objects.create(
        offer=offer, version=version, created_by=user, created_by_side=side, **fields
    )
    set_progress(offer, MatchOffer.Progress.BRIEF)
    card(
        offer,
        user,
        side,
        "brief",
        f"제작 가이드 v{version}이 전달되었습니다. 인플루언서가 확인하면 제작이 시작됩니다.",
        {"brief_id": brief.pk, "version": version},
    )
    return brief


def acknowledge_brief(offer, user, side, data):
    """인플루언서가 최신 가이드 확인을 기록하고 제작 단계로 넘긴다."""
    brief = latest_brief(offer)
    if not brief:
        raise ValidationError("확인할 제작 가이드가 없습니다.")
    if "version" in data and data["version"] != brief.version:
        raise ValidationError("새 제작 가이드가 전달되었습니다. 최신 버전을 확인해 주세요.")
    if brief.acknowledged_at:
        raise ValidationError("이미 확인한 가이드입니다.")
    brief.acknowledged_by, brief.acknowledged_at = user, timezone.now()
    brief.save(update_fields=["acknowledged_by", "acknowledged_at"])
    set_progress(offer, MatchOffer.Progress.PRODUCTION)
    record(offer, f"인플루언서가 제작 가이드 v{brief.version}을 확인했습니다. 제작이 시작됩니다.")
    return brief


def submit_work(offer, user, side, data):
    """인플루언서가 기획안이나 영상 초안을 제출한다."""
    kind = str(data.get("kind", "")).upper()
    if kind not in [Submission.Kind.PLAN, Submission.Kind.DRAFT]:
        raise ValidationError("제출 종류를 선택해 주세요.")
    brief = latest_brief(offer)
    if not brief or not brief.acknowledged_at:
        raise ValidationError("제작 가이드 확인 후 제출할 수 있습니다.")
    note = str(data.get("note", "")).strip()
    url = http_url(str(data.get("url", "")))
    if len(note) > MESSAGE_LIMIT:
        raise ValidationError("메모 길이를 확인해 주세요.")
    if offer.submissions.filter(kind=kind, status=Submission.Status.SUBMITTED).exists():
        raise ValidationError("이전 제출물의 검수가 끝난 뒤 새 버전을 제출할 수 있습니다.")
    version = offer.submissions.filter(kind=kind).count() + 1
    submission = Submission.objects.create(
        offer=offer, kind=kind, version=version, url=url, note=note, submitted_by=user
    )
    set_progress(offer, MatchOffer.Progress.REVIEW)
    label = "기획안" if kind == Submission.Kind.PLAN else "영상 초안"
    card(
        offer,
        user,
        "creator",
        "submission",
        f"{label} v{version}이 제출되었습니다. 광고주의 검수를 기다립니다.",
        {"submission_id": submission.pk, "kind": kind, "version": version},
    )
    return submission


def review_submission(offer, user, side, data):
    """광고주·운영자가 대기 중인 제출물을 승인하거나 수정을 요청한다."""
    try:
        submission = offer.submissions.get(
            pk=int(data.get("submission_id", 0)), status=Submission.Status.SUBMITTED
        )
    except (Submission.DoesNotExist, ValueError, TypeError):
        raise ValidationError("검수 대기 중인 제출물을 찾지 못했습니다.") from None
    decision = str(data.get("decision", ""))
    if decision not in ["approve", "changes"]:
        raise ValidationError("승인 또는 수정 요청을 선택해 주세요.")
    note = str(data.get("note", "")).strip()
    if len(note) > MESSAGE_LIMIT:
        raise ValidationError("검수 의견은 3000자 이하로 입력해 주세요.")
    if decision == "changes" and not note and not data.get("comments"):
        raise ValidationError("수정 요청에는 의견이나 타임코드 메모가 필요합니다.")
    comments = data.get("comments") or []
    if not isinstance(comments, list) or len(comments) > 50:
        raise ValidationError("검수 의견은 50개까지 등록할 수 있습니다.")
    submission.status = (
        Submission.Status.APPROVED if decision == "approve" else Submission.Status.CHANGES_REQUESTED
    )
    submission.review_note = note
    submission.reviewed_by, submission.reviewed_at = user, timezone.now()
    submission.save(update_fields=["status", "review_note", "reviewed_by", "reviewed_at"])
    for item in comments:
        if not isinstance(item, dict):
            raise ValidationError("검수 의견 형식을 확인해 주세요.")
        text = str(item.get("text", "")).strip()
        seconds = item.get("seconds")
        kind = str(item.get("kind", "REQUIRED")).upper()
        if not text or len(text) > 1000 or kind not in COMMENT_KINDS:
            raise ValidationError("검수 의견 내용을 확인해 주세요.")
        if seconds is not None and (not isinstance(seconds, int) or seconds < 0 or seconds > 86400):
            raise ValidationError("타임코드는 영상 내 초 단위로 입력해 주세요.")
        ReviewComment.objects.create(
            submission=submission,
            author=user,
            side=side,
            seconds=seconds,
            kind=kind,
            text=text,
        )
    if decision == "approve":
        progress = (
            MatchOffer.Progress.SCHEDULED
            if submission.kind == Submission.Kind.DRAFT
            else MatchOffer.Progress.PRODUCTION
        )
        summary = "승인되었습니다."
    else:
        progress = MatchOffer.Progress.PRODUCTION
        requested = offer.submissions.filter(
            kind=Submission.Kind.DRAFT, status=Submission.Status.CHANGES_REQUESTED
        ).count()
        summary = "수정이 요청되었습니다."
        if submission.kind == Submission.Kind.DRAFT and requested > offer.revisions:
            summary += (
                f" 약속된 수정 횟수({offer.revisions}회)를 넘긴 요청입니다. "
                "추가 비용·범위를 포투런과 협의해 주세요."
            )
    set_progress(offer, progress)
    label = "기획안" if submission.kind == Submission.Kind.PLAN else "영상 초안"
    card(
        offer,
        user,
        side,
        "review",
        f"{label} v{submission.version} {summary}",
        {
            "submission_id": submission.pk,
            "decision": decision,
            "comments": submission.comments.count(),
        },
    )
    return submission


def resolve_comment(offer, user, side, data):
    """인플루언서가 검수 의견의 반영 여부를 표시한다."""
    try:
        comment = ReviewComment.objects.get(
            pk=int(data.get("comment_id", 0)), submission__offer=offer
        )
    except (ReviewComment.DoesNotExist, ValueError, TypeError):
        raise ValidationError("검수 의견을 찾지 못했습니다.") from None
    comment.resolved = data.get("resolved") is True
    comment.save(update_fields=["resolved"])
    return comment


def report_live(offer, user, side, data):
    """인플루언서가 콘텐츠 공개 사실과 링크를 등록한다."""
    if offer.progress != MatchOffer.Progress.SCHEDULED and not (
        offer.progress == MatchOffer.Progress.LIVE
        and hasattr(offer, "publication")
        and not offer.publication.confirmed_at
    ):
        raise ValidationError("최종 승인 후 공개된 콘텐츠만 등록할 수 있습니다.")
    url = http_url(str(data.get("url", "")))
    published = None
    if data.get("published_at"):
        published = parse_datetime(str(data["published_at"]))
        if published is None:
            raise ValidationError("공개 시각 형식을 확인해 주세요.")
        if timezone.is_naive(published):
            # datetime-local 입력에는 시간대가 없어 서비스 기준 시간대로 해석한다.
            published = timezone.make_aware(published, timezone.get_default_timezone())
    video_id = youtube_video_id(url)
    previous = Publication.objects.filter(offer=offer).values_list("video_id", flat=True).first()
    publication, _ = Publication.objects.update_or_create(
        offer=offer,
        defaults={
            "url": url,
            "published_at": published,
            "reported_by": user,
            "video_id": video_id,
        },
    )
    # get_offer()가 미리 읽은 역방향 관계도 새 저장 결과로 갱신한다.
    offer.publication = publication
    if previous is not None and previous != video_id:
        # 다른 영상으로 교체되면 이전 집계를 폐기한다.
        publication.metrics, publication.metrics_at = {}, None
        publication.save(update_fields=["metrics", "metrics_at"])
    if publication.confirmed_at:
        publication.confirmed_by = publication.confirmed_at = None
        publication.checks = {}
        publication.save(update_fields=["confirmed_by", "confirmed_at", "checks"])
    set_progress(offer, MatchOffer.Progress.LIVE)
    card(
        offer,
        user,
        "creator",
        "live",
        "콘텐츠가 공개되었습니다. 광고주가 광고 표기와 링크를 확인합니다.",
        {"url": url},
    )
    return publication


def verify_live(offer, user, side, data):
    """광고주·운영자가 공개 링크와 광고 표기를 확인해 기록한다."""
    publication = getattr(offer, "publication", None)
    if not publication:
        raise ValidationError("등록된 공개 콘텐츠가 없습니다.")
    if publication.confirmed_at:
        raise ValidationError("이미 공개 확인이 완료되었습니다.")
    checks = data.get("checks") or {}
    if (
        not isinstance(checks, dict)
        or not set(checks).issubset(LIVE_CHECKS)
        or not any(checks.values())
    ):
        raise ValidationError("확인 항목을 다시 선택해 주세요.")
    publication.checks = {key: value is True for key, value in checks.items()}
    publication.confirmed_by, publication.confirmed_at = user, timezone.now()
    publication.save(update_fields=["checks", "confirmed_by", "confirmed_at"])
    card(
        offer,
        user,
        side,
        "live_confirmed",
        "광고주가 공개 콘텐츠와 광고 표기를 확인했습니다. 지급 완료 후 정산을 기록해 주세요.",
        {"checks": publication.checks},
    )
    return publication


def report_settlement(offer, user, side, data):
    """광고주·운영자가 외부 지급 완료를 보고한다. 공개 확인이 끝난 협업만 가능하다."""
    publication = getattr(offer, "publication", None)
    if offer.progress != MatchOffer.Progress.LIVE or not (publication and publication.confirmed_at):
        raise ValidationError("공개 확인이 완료된 협업만 정산을 기록할 수 있습니다.")
    settlement, _ = Settlement.objects.get_or_create(offer=offer)
    if settlement.status != Settlement.Status.PENDING:
        raise ValidationError("이미 지급 완료가 보고되었습니다.")
    note = str(data.get("note", "")).strip()
    if len(note) > 1000:
        raise ValidationError("지급 메모는 1000자 이하로 입력해 주세요.")
    amount = data.get("amount")
    if amount in (None, ""):
        amount = None
    else:
        try:
            amount = int(amount)
        except (TypeError, ValueError):
            raise ValidationError("지급액을 확인해 주세요.") from None
        if amount <= 0 or amount > 100_000_000_000:
            raise ValidationError("지급액을 확인해 주세요.")
    settlement.status = Settlement.Status.PAID
    settlement.amount = amount
    settlement.note = note
    settlement.reported_by, settlement.reported_at = user, timezone.now()
    settlement.save(update_fields=["status", "amount", "note", "reported_by", "reported_at"])
    card(
        offer,
        user,
        side,
        "settlement_report",
        (f"{amount:,}원 지급이 보고되었습니다." if amount else "지급 완료가 보고되었습니다.")
        + " 인플루언서가 수령을 확인하면 협업이 완료됩니다.",
        {"amount": amount},
    )
    return settlement


def confirm_settlement(offer, user, side, data):
    """인플루언서가 지급 수령을 확인하고 협업을 완료한다."""
    settlement = getattr(offer, "settlement", None)
    if not settlement or settlement.status != Settlement.Status.PAID:
        raise ValidationError("확인할 지급 보고가 없습니다.")
    settlement.status = Settlement.Status.CONFIRMED
    settlement.confirmed_by, settlement.confirmed_at = user, timezone.now()
    settlement.save(update_fields=["status", "confirmed_by", "confirmed_at"])
    set_progress(offer, MatchOffer.Progress.SETTLED)
    offer.next_update_at = None
    offer.save(update_fields=["next_update_at", "updated_at"])
    record(offer, "인플루언서가 지급 수령을 확인했습니다. 이번 협업이 완료되었습니다.")
    return settlement


# 허용 측 → 실행 함수. 모든 핸들러는 (offer, user, side, data)를 받는다.
ACTIONS = {
    "share_brief": ({"business"}, share_brief),
    "acknowledge_brief": ({"creator"}, acknowledge_brief),
    "submit_work": ({"creator"}, submit_work),
    "review": ({"business"}, review_submission),
    "resolve_comment": ({"creator"}, resolve_comment),
    "report_live": ({"creator"}, report_live),
    "verify_live": ({"business"}, verify_live),
    "report_settlement": ({"business"}, report_settlement),
    "confirm_settlement": ({"creator"}, confirm_settlement),
}


def apply_action(offer, user, side, action, data):
    if action not in ACTIONS:
        raise ValidationError("사용할 수 없는 진행 작업입니다.")
    allowed, handler = ACTIONS[action]
    if side not in allowed:
        raise ValidationError("현재 역할에서는 사용할 수 없는 작업입니다.")
    if offer.status != "CONFIRMED" or is_closed_offer(offer):
        raise ValidationError("최종 조건이 확정된 협업에서만 진행할 수 있습니다.")
    from .advertiser_services import require_collaboration_member

    require_collaboration_member(offer)
    return handler(offer, user, side, data)


def available_actions(offer, side):
    """현재 단계에서 이 사용자에게 보여줄 카드 액션 목록."""
    if offer.status != "CONFIRMED" or is_closed_offer(offer):
        return []
    from .advertiser_services import approved_business

    if not approved_business(offer.advertiser):
        return []
    progress = offer.progress
    brief = latest_brief(offer)
    actions = []
    if side == "business":
        if progress in [
            MatchOffer.Progress.NONE,
            MatchOffer.Progress.BRIEF,
            MatchOffer.Progress.PRODUCTION,
            MatchOffer.Progress.REVIEW,
        ]:
            actions.append("share_brief")
        if offer.submissions.filter(status=Submission.Status.SUBMITTED).exists():
            actions.append("review")
        publication = getattr(offer, "publication", None)
        if publication and not publication.confirmed_at:
            actions.append("verify_live")
        settlement = getattr(offer, "settlement", None)
        if (
            progress == MatchOffer.Progress.LIVE
            and publication
            and publication.confirmed_at
            and (not settlement or settlement.status == Settlement.Status.PENDING)
        ):
            actions.append("report_settlement")
    else:
        if brief and not brief.acknowledged_at:
            actions.append("acknowledge_brief")
        if brief and brief.acknowledged_at:
            actions += ["submit_plan", "submit_draft"]
        if ReviewComment.objects.filter(submission__offer=offer, resolved=False).exists():
            actions.append("resolve_comment")
        if progress in [MatchOffer.Progress.SCHEDULED, MatchOffer.Progress.LIVE]:
            publication = getattr(offer, "publication", None)
            if not publication or not publication.confirmed_at:
                actions.append("report_live")
        settlement = getattr(offer, "settlement", None)
        if settlement and settlement.status == Settlement.Status.PAID:
            actions.append("confirm_settlement")
    return actions


def mark_read(offer, user, last_read_id):
    try:
        requested = max(0, int(last_read_id))
    except (TypeError, ValueError):
        raise ValidationError("읽음 위치를 확인해 주세요.") from None
    last_id = offer.messages.order_by("-id").values_list("id", flat=True).first() or 0
    cursor, _ = RoomReadCursor.objects.get_or_create(**room_parent(offer), user=user)
    # 오래된 탭·느린 응답이 이미 읽은 위치를 되돌리지 않게 원자적으로 증가시킨다.
    target = min(requested, last_id)
    changed = RoomReadCursor.objects.filter(pk=cursor.pk, last_read_id__lt=target).update(
        last_read_id=target
    )
    if changed and not isinstance(offer, InquiryThread):
        from .room_events import signal_after_commit

        signal_after_commit(offer.pk)
    cursor.refresh_from_db()
    return cursor


def unread_count(offer, user):
    cursor = RoomReadCursor.objects.filter(**room_parent(offer), user=user).first()
    last_read = cursor.last_read_id if cursor else 0
    return offer.messages.filter(id__gt=last_read).exclude(author=user).count()


def message_data(message, user):
    return {
        "id": message.pk,
        "context_thread": f"offer:{message.offer_id}"
        if message.offer_id
        else f"inquiry:{message.inquiry_id}"
        if message.inquiry_id
        else None,
        "reply_to": (
            {
                "id": message.reply_to_id,
                "side": message.reply_to.side,
                "text": message.reply_to.text[:160] or "첨부 자료",
            }
            if message.reply_to_id
            and (
                (message.session_id and message.reply_to.session_id == message.session_id)
                or (
                    (message.offer_id is not None or message.inquiry_id is not None)
                    and message.reply_to.offer_id == message.offer_id
                    and message.reply_to.inquiry_id == message.inquiry_id
                )
            )
            and message.reply_to.kind == "TEXT"
            else None
        ),
        "kind": message.kind,
        "side": message.side,
        "text": message.text,
        "payload": message.payload,
        "mine": message.author_id == user.pk if message.author_id else False,
        "created_at": message.created_at,
    }


def brief_data(brief):
    if not brief:
        return None
    return {
        "id": brief.pk,
        "version": brief.version,
        "key_points": brief.key_points,
        "required": brief.required,
        "forbidden": brief.forbidden,
        "notes": brief.notes,
        "created_by_side": brief.created_by_side,
        "acknowledged_at": brief.acknowledged_at,
        "created_at": brief.created_at,
    }


def submission_data(submission):
    return {
        "id": submission.pk,
        "kind": submission.kind,
        "version": submission.version,
        "url": submission.url,
        "note": submission.note,
        "status": submission.status,
        "status_label": submission.get_status_display(),
        "review_note": submission.review_note,
        "reviewed_at": submission.reviewed_at,
        "created_at": submission.created_at,
        "comments": [
            {
                "id": comment.pk,
                "seconds": comment.seconds,
                "kind": comment.kind,
                "text": comment.text,
                "side": comment.side,
                "resolved": comment.resolved,
                "created_at": comment.created_at,
            }
            for comment in submission.comments.all()
        ],
    }


def publication_data(publication):
    if not publication:
        return None
    return {
        "url": publication.url,
        "video_id": publication.video_id,
        "metrics": publication.metrics,
        "metrics_at": publication.metrics_at,
        "published_at": publication.published_at,
        "checks": publication.checks,
        "confirmed_at": publication.confirmed_at,
    }


def settlement_data(settlement):
    if not settlement:
        return None
    return {
        "status": settlement.status,
        "status_label": settlement.get_status_display(),
        "amount": settlement.amount,
        "note": settlement.note,
        "reported_at": settlement.reported_at,
        "confirmed_at": settlement.confirmed_at,
    }


ROOM_PAGE_SIZE = 50
ROOM_CATCHUP_PAGE_SIZE = 200


ROOM_CONTEXT_PAGE_SIZE = 20


def context_page(
    offer,
    *,
    brief_before=None,
    submission_before=None,
    brief_id=None,
    submission_id=None,
    messages=(),
):
    """작업 기록은 페이지로 읽되 현재 작업과 화면의 메시지 카드 대상은 함께 제공한다."""

    def page(manager, before, target):
        if target is not None:
            return list(manager.filter(pk=target)), None
        query = manager.all()
        if before is not None:
            query = query.filter(pk__lt=before)
        rows = list(query.order_by("-pk")[: ROOM_CONTEXT_PAGE_SIZE + 1])
        return rows[:ROOM_CONTEXT_PAGE_SIZE], rows[ROOM_CONTEXT_PAGE_SIZE - 1].pk if len(
            rows
        ) > ROOM_CONTEXT_PAGE_SIZE else None

    briefs, brief_cursor = page(offer.briefs, brief_before, brief_id)
    submissions, submission_cursor = page(offer.submissions, submission_before, submission_id)
    brief_ids = {
        m.payload.get("brief_id") for m in messages if type(m.payload.get("brief_id")) is int
    }
    submission_ids = {
        m.payload.get("submission_id")
        for m in messages
        if type(m.payload.get("submission_id")) is int
    }
    if submission_before is None and submission_id is None:
        for kind in Submission.Kind:
            latest = offer.submissions.filter(kind=kind).order_by("-version").first()
            if latest:
                submissions.append(latest)
    briefs = {row.pk: row for row in briefs}
    submissions = {row.pk: row for row in submissions}
    briefs.update({row.pk: row for row in offer.briefs.filter(pk__in=brief_ids - briefs.keys())})
    submissions.update(
        {
            row.pk: row
            for row in offer.submissions.filter(pk__in=submission_ids - submissions.keys())
        }
    )
    from django.db.models import prefetch_related_objects

    prefetch_related_objects(list(submissions.values()), "comments")
    return {
        "briefs": [
            brief_data(row)
            for row in sorted(briefs.values(), key=lambda row: row.version, reverse=True)
        ],
        "submissions": [
            submission_data(row)
            for row in sorted(submissions.values(), key=lambda row: (row.kind, row.version))
        ],
        "history": {"brief_before": brief_cursor, "submission_before": submission_cursor},
    }


def room_state(offer, user, side, after=0, before=0, *, include_context=True, paged_context=False):
    """대화방 화면에 필요한 진행 객체·메시지·읽음 정보를 한 번에 돌려준다."""
    if before:
        messages = list(
            offer.messages.select_related("reply_to")
            .filter(id__lt=before)
            .order_by("-id")[:ROOM_PAGE_SIZE]
        )[::-1]
        has_more = offer.messages.filter(id__lt=messages[0].id).exists() if messages else False
    elif after:
        messages = list(
            offer.messages.select_related("reply_to")
            .filter(id__gt=after)
            .order_by("id")[:ROOM_CATCHUP_PAGE_SIZE]
        )
        has_more = False
    else:
        messages = list(offer.messages.select_related("reply_to").order_by("-id")[:ROOM_PAGE_SIZE])[
            ::-1
        ]
        has_more = offer.messages.filter(id__lt=messages[0].id).exists() if messages else False
    peer_id = (
        offer.channel.user_id
        if side == "business"
        else offer.business.user_id
        if offer.business
        else None
    )
    cursors = {
        row.user_id: row
        for row in RoomReadCursor.objects.filter(offer=offer, user_id__in=[user.pk, peer_id])
    }
    cursor, peer = cursors.get(user.pk), cursors.get(peer_id)
    last_read = cursor.last_read_id if cursor else 0
    offer._room_latest_brief = latest_brief(offer)
    blocked = send_block_reason(offer, side)
    from billing.access import access_data, access_map

    metrics_access = (
        access_data(
            offer.channel_id,
            access_map(offer.business, [offer.channel_id])
            if side == "business" and offer.business
            else {},
        )
        if side == "business"
        else {"state": "FREE", "expires_at": None}
    )
    result = {
        "last_read": cursor.last_read_id if cursor else 0,
        "peer_last_read": peer.last_read_id if peer else 0,
        "has_more": has_more,
        "record_tools": True,
        "personal_archive": True,
        "archived": ChatArchive.objects.filter(offer=offer, user=user, surface=side).exists(),
        "open": room_open(offer),
        "conversation_open": conversation_open(offer),
        "followup_at": (
            offer.settlement.confirmed_at
            if offer.progress == "SETTLED" and conversation_open(offer)
            else None
        ),
        "new_proposal_target": (
            {"advertiser_id": str(offer.advertiser_id), "channel_id": str(offer.channel_id)}
            if offer.progress == "SETTLED"
            and conversation_open(offer)
            and offer.channel.status == "CONNECTED"
            and offer.channel.collaboration.prices.filter(amount__gt=0).exists()
            else None
        ),
        "can_send": not bool(blocked),
        "send_block_reason": blocked,
        "progress": offer.progress,
        "progress_label": offer.get_progress_display(),
        "messages": [message_data(message, user) for message in messages],
        "last_id": (messages[-1].id if messages else after)
        if after and not include_context
        else offer.messages.order_by("-id").values_list("id", flat=True).first() or 0,
        "has_newer": bool(
            after
            and len(messages) == ROOM_CATCHUP_PAGE_SIZE
            and offer.messages.filter(id__gt=messages[-1].id).exists()
        ),
        "unread": offer.messages.filter(id__gt=last_read).exclude(author=user).count(),
        "actions": available_actions(offer, side),
        "metrics_access": metrics_access,
    }
    if not include_context:
        return result
    # 채팅 자체는 무료로 이어가되 최신 분석은 응답 직렬화 직전에 마스킹한다.
    publication = publication_data(getattr(offer, "publication", None))
    if publication and metrics_access["state"] in {"LOCKED", "EXPIRED"}:
        publication["metrics"] = {}
        publication["metrics_at"] = None
    context = (
        context_page(offer, messages=messages)
        if paged_context
        else {
            "briefs": [brief_data(brief) for brief in offer.briefs.order_by("-version")],
            "submissions": [
                submission_data(submission)
                for submission in offer.submissions.prefetch_related("comments").order_by(
                    "kind", "version"
                )
            ],
        }
    )
    result.update(
        {
            "brief": brief_data(latest_brief(offer)),
            **context,
            "publication": publication,
            "settlement": settlement_data(getattr(offer, "settlement", None)),
        }
    )
    return result
