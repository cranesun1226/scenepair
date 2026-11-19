import asyncio
import json
import logging
import re
import uuid
from datetime import timedelta
from functools import wraps
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files import File
from django.db import transaction
from django.db.models import Sum
from django.http import FileResponse, HttpResponse, JsonResponse, StreamingHttpResponse
from django.middleware.csrf import get_token
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.views.decorators.http import require_http_methods

from matching.api import surface_api
from matching.views import require_console_access

from . import exports, followups, guest, media, quotas
from .errors import ReviewError
from .models import ACTIVE, PROCESSING, ReviewAction, ReviewUsage, VideoReview
from .pipeline import ranges
from .policy import CATEGORIES, LIMITATIONS, POLICY_VERSION, SOURCES
from .storage import USAGE_KEY, directory, remove_files, save_upload

logger = logging.getLogger(__name__)

VIDEO_LIMIT = 200 * 1024 * 1024
DOCUMENT_LIMIT = 10 * 1024 * 1024
# The list is polled; never load transcripts, checkpoints or results just to show a title.
SUMMARY_FIELDS = ("id", "title", "status", "created_at", "expires_at", "error_code")
# Real QuickTime files may start with a free-space or wide atom; ffprobe is the real validation.
CONTAINER_ATOMS = {b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip", b"pnot"}
# A stop or restart is not the input's fault, so the retry it forces is not counted.
FREE_RETRY = {"WORKER_RESTARTED"}


def available():
    return settings.VIDEO_REVIEW_ENABLED and bool(settings.VIDEO_REVIEW_OPENAI_API_KEY)


def api(side, methods):
    def decorate(view):
        @surface_api(side, authenticated=False, beta_review=True)
        @require_http_methods(methods)
        @wraps(view)
        def wrapped(request, **kwargs):
            preview = guest.enabled(side)
            if preview:
                request.review_guest = guest.identify(request)
                if request.review_guest is None:
                    if request.method == "GET" and not kwargs:
                        request.review_guest = uuid.uuid4()
                    else:
                        return JsonResponse({"error": "GUEST_SESSION_EXPIRED"}, status=403)
            else:
                from creators.models import CreatorProfile
                from matching.models import BusinessAccount

                model = BusinessAccount if side == "business" else CreatorProfile
                if (
                    not request.user.is_authenticated
                    or not request.user.is_active
                    or not model.objects.filter(user=request.user).exists()
                ):
                    return JsonResponse({"error": "LOGIN_REQUIRED"}, status=401)
                require_console_access(request.user, side)
            try:
                response = view(request, side=side, **kwargs)
                if preview and request.method == "GET" and not kwargs:
                    response.set_signed_cookie(
                        guest.COOKIE,
                        str(request.review_guest),
                        salt=guest.SALT,
                        max_age=guest.TTL,
                        httponly=True,
                        secure=settings.SESSION_COOKIE_SECURE,
                        samesite="Lax",
                        path="/api/matching/video-reviews/",
                    )
                response["Referrer-Policy"] = "no-referrer"
                return response
            except ReviewError as exc:
                status = (
                    503
                    if exc.code == "REVIEW_UNAVAILABLE"
                    else 409
                    if exc.code in {"REVIEW_BUSY", "RETRY_LIMIT", "FOLLOWUP_BUSY"}
                    else 429
                    if exc.code
                    in {
                        "REVIEW_LIMIT",
                        "GUEST_REVIEW_LIMIT",
                        "QUESTION_LIMIT",
                        "REEVALUATION_LIMIT",
                    }
                    else 400
                )
                return JsonResponse({"error": exc.code}, status=status)

        return wrapped

    return decorate


def summary(row):
    return {
        "id": str(row.pk),
        "title": row.title,
        "status": row.status,
        "status_label": row.get_status_display(),
        "created_at": row.created_at.isoformat(),
        "expires_at": row.expires_at.isoformat(),
        "error_code": row.error_code,
    }


def detail(row, side):
    prefix = "matching" if side == "creator" else "business"
    base = f"/api/{prefix}/video-reviews/{row.pk}/files/"
    return {
        **summary(row),
        "duration": row.duration,
        "category": row.category,
        "guideline_name": row.guideline_name,
        "video_name": row.video_name,
        "video_url": base + "video/",
        "guideline_url": base + "guideline/",
        "clip_urls": [base + f"clip-{i}/" for i in range(len(row.segments))] if row.frames else [],
        "export_url": f"/api/{prefix}/video-reviews/{row.pk}/exports/",
        "media": row.media,
        "requirements": row.requirements,
        "transcript": row.transcript,
        "transcription_language": row.proposal.get("transcription_language", ""),
        # Checkpoints (overview frames, paid batch responses) stay server-side.
        "proposal": {
            key: row.proposal[key] for key in ("segments", "reason") if key in row.proposal
        },
        "segments": row.segments,
        "frames": [{**f, "url": base + f"frame-{f['id']}/"} for f in row.frames],
        "result": row.result,
        "attempts": row.attempts,
        "conversation": followups.public(row, base),
        "revisions": [
            {
                "id": item["id"],
                "at": item["at"],
                "reason": item["reason"],
                "requirement_ids": item["requirement_ids"],
                "before": [r["state"] for r in item["before"]],
                "after": [r["state"] for r in item["after"]],
            }
            for item in row.revisions
        ],
        "parent_id": str(row.parent_id) if row.parent_id else None,
        "comparison": {
            key: row.comparison[key]
            for key in ("parent", "parent_title", "changed", "matched_ratio", "fallback")
            if key in row.comparison
        },
        "followups": (
            {
                "questions": quotas.remaining(row, ReviewAction.Kind.QUESTION),
                "reevaluations": quotas.remaining(row, ReviewAction.Kind.REEVALUATION),
            }
            if row.status == "COMPLETED"
            else None
        ),
    }


def owned(request, side):
    scope = (
        {"owner__isnull": True, "guest_key": request.review_guest}
        if guest.enabled(side)
        else {"owner": request.user, "guest_key__isnull": True}
    )
    return VideoReview.objects.filter(**scope, side=side, expires_at__gt=timezone.now())


def check_limit(user):
    rows = VideoReview.objects.filter(owner=user, expires_at__gt=timezone.now())
    if (
        rows.filter(status__in=ACTIVE).count() >= 3
        or ReviewUsage.objects.filter(
            owner=user, day=timezone.localdate(), submissions__gte=10
        ).exists()
    ):
        raise ReviewError("REVIEW_LIMIT")


def check_capacity(incoming):
    # The worker's disk walk lags behind uploads, so also count every upload row at once.
    used = max(
        cache.get(USAGE_KEY) or 0,
        VideoReview.objects.aggregate(total=Sum("upload_bytes"))["total"] or 0,
    )
    if used + incoming > settings.VIDEO_REVIEW_STORAGE_LIMIT_BYTES:
        logger.warning("Video review storage limit reached; new submissions are refused")
        raise ReviewError("REVIEW_UNAVAILABLE")


def spend_retry(row):
    if row.error_code in FREE_RETRY:
        return
    if row.attempts >= 2:
        raise ReviewError("RETRY_LIMIT")
    row.attempts += 1


def collection_view(side):
    @api(side, ["GET", "POST"])
    def view(request, side):
        if request.method == "GET":
            return JsonResponse(
                {
                    "available": available(),
                    "csrf_token": get_token(request),
                    "reviews": [
                        summary(row)
                        for row in owned(request, side)
                        .only(*SUMMARY_FIELDS)
                        .order_by("-created_at")[:50]
                    ],
                    "limits": {
                        "video_bytes": VIDEO_LIMIT,
                        "document_bytes": DOCUMENT_LIMIT,
                        "duration_seconds": 1800,
                        "retention_days": 7,
                    },
                    "policy_version": POLICY_VERSION,
                    "sources": SOURCES,
                    "limitations": LIMITATIONS,
                }
            )
        if not available():
            raise ReviewError("REVIEW_UNAVAILABLE")
        if (
            int(request.META.get("CONTENT_LENGTH") or 0)
            > VIDEO_LIMIT + DOCUMENT_LIMIT + 1024 * 1024
        ):
            raise ReviewError("FILE_TOO_LARGE")
        key = uuid.UUID(request.POST.get("client_key", ""))
        existing = owned(request, side).filter(client_key=key).first()
        if existing:
            return JsonResponse({"review": detail(existing, side)})
        guideline, video = request.FILES.get("guideline"), request.FILES.get("video")
        parent = None
        if request.POST.get("parent"):
            # A revision reuses the earlier guideline and its extracted requirements.
            parent = owned(request, side).filter(pk=uuid.UUID(request.POST["parent"])).first()
            if parent is None or parent.status != "COMPLETED":
                raise ReviewError("PARENT_UNAVAILABLE")
            parent_guideline = directory(parent.pk) / ("guideline" + parent.guideline_suffix)
            if not parent_guideline.is_file():
                raise ReviewError("PARENT_UNAVAILABLE")
            guideline = File(parent_guideline.open("rb"), name=parent.guideline_name)
        if not guideline or not video:
            raise ReviewError("REVIEW_INPUTS_REQUIRED")
        gs, vs = Path(guideline.name).suffix.lower(), Path(video.name).suffix.lower()
        if gs not in {".pdf", ".docx", ".txt", ".md"} or vs not in {".mp4", ".mov", ".webm"}:
            raise ReviewError("UNSUPPORTED_FILE")
        if not 0 < guideline.size <= DOCUMENT_LIMIT or not 0 < video.size <= VIDEO_LIMIT:
            raise ReviewError("FILE_TOO_LARGE")
        header = video.read(16)
        video.seek(0)
        if (vs == ".webm" and not header.startswith(b"\x1aE\xdf\xa3")) or (
            vs != ".webm" and header[4:8] not in CONTAINER_ATOMS
        ):
            raise ReviewError("INVALID_VIDEO")
        check_capacity(guideline.size + video.size)
        category = parent.category if parent else request.POST.get("category", "general")
        language = (
            parent.proposal.get("transcription_language", "ko")
            if parent
            else request.POST.get("transcription_language", "ko")
        )
        if language not in {"", "ko", "en", "ja", "zh"}:
            raise ReviewError("INVALID_REQUEST")
        title = request.POST.get("title", "").strip() or (
            f"{parent.title[:100]} · 수정본" if parent else Path(video.name).stem
        )
        if category not in CATEGORIES or len(title) > 120:
            raise ReviewError("INVALID_REQUEST")
        review_id = uuid.uuid4()
        try:
            with transaction.atomic():
                # Serialize submissions across both roles for this account.
                if guest.enabled(side):
                    from accounts.entry import fingerprint
                    from accounts.models import EntryLimit

                    EntryLimit.objects.select_for_update().get_or_create(
                        key=fingerprint("guest-review:global")
                    )
                else:
                    get_user_model().objects.select_for_update().get(pk=request.user.pk)
                existing = owned(request, side).filter(client_key=key).first()
                if existing:
                    return JsonResponse({"review": detail(existing, side)})
                usage = None
                if guest.enabled(side):
                    guest.limit(request)
                    if owned(request, side).filter(status__in=ACTIVE).count() >= 3:
                        raise ReviewError("GUEST_REVIEW_LIMIT")
                else:
                    check_limit(request.user)
                    usage, _ = ReviewUsage.objects.get_or_create(
                        owner=request.user, day=timezone.localdate()
                    )
                size = save_upload(review_id, "guideline" + gs, guideline, DOCUMENT_LIMIT)
                size += save_upload(review_id, "video" + vs, video, VIDEO_LIMIT)
                row = VideoReview.objects.create(
                    id=review_id,
                    owner=None if guest.enabled(side) else request.user,
                    guest_key=request.review_guest if guest.enabled(side) else None,
                    side=side,
                    client_key=key,
                    title=title,
                    guideline_name=Path(guideline.name).name[:180],
                    video_name=Path(video.name).name[:180],
                    guideline_suffix=gs,
                    video_suffix=vs,
                    upload_bytes=size,
                    category=category,
                    proposal={"transcription_language": language},
                    parent_id=parent.pk if parent else None,
                    guideline_text=parent.guideline_text if parent else "",
                    consented_at=timezone.now(),
                    expires_at=timezone.now() + timedelta(days=7),
                )
                if usage is not None:
                    usage.submissions += 1
                    usage.save(update_fields=["submissions"])
        except Exception:
            remove_files(review_id)
            raise
        finally:
            if parent is not None:
                guideline.close()
        return JsonResponse({"review": detail(row, side)}, status=201)

    return view


def review_view(side):
    @api(side, ["GET", "POST"])
    def view(request, side, review_id):
        if request.method == "GET":
            return JsonResponse({"review": detail(owned(request, side).get(pk=review_id), side)})
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ReviewError("INVALID_REQUEST")
        with transaction.atomic():
            row = owned(request, side).select_for_update().get(pk=review_id)
            action = data.get("action")
            if row.status in PROCESSING:
                raise ReviewError("REVIEW_BUSY")
            if action in {"ask", "reevaluate"}:
                if not available():
                    raise ReviewError("REVIEW_UNAVAILABLE")
                if action == "ask":
                    followups.enqueue_question(row, data.get("question"))
                else:
                    followups.enqueue_reevaluation(
                        row,
                        data.get("requirement_ids"),
                        data.get("reason"),
                        f"user:{request.user.pk}" if row.owner_id else "guest",
                    )
                return JsonResponse({"review": detail(row, side)})
            if action == "delete":
                row.delete()
                return JsonResponse({"deleted": True})
            if not available():
                raise ReviewError("REVIEW_UNAVAILABLE")
            if action == "confirm_segments":
                # Lost responses are safe to resubmit once queued; no second provider task is created.
                selected = ranges(data.get("segments"), row.duration or 0)
                if row.status == "QUEUED_REVIEW" and selected == row.segments:
                    return JsonResponse({"review": detail(row, side)})
                if row.status not in {"AWAITING_SEGMENT", "FAILED"} or not row.requirements:
                    raise ReviewError("REVIEW_BUSY")
                if row.status == "FAILED":
                    spend_retry(row)
                row.segments = selected
                row.frames = []
                row.result = {}
                row.status = "QUEUED_REVIEW"
            elif action == "retry" and row.status == "FAILED":
                spend_retry(row)
                row.status = "QUEUED_REVIEW" if row.segments else "QUEUED"
            else:
                raise ReviewError("INVALID_REQUEST")
            row.error_code = ""
            row.save()
        return JsonResponse({"review": detail(row, side)})

    return view


def file_view(side):
    @api(side, ["GET"])
    def view(request, side, review_id, asset):
        row = owned(request, side).get(pk=review_id)
        if asset == "captions":

            def stamp(value):
                millis = round(value * 1000)
                return f"{millis // 3600000:02}:{millis // 60000 % 60:02}:{millis // 1000 % 60:02}.{millis % 1000:03}"

            text = "WEBVTT\n\n" + "\n\n".join(
                f"{stamp(item['start'])} --> {stamp(item['end'])}\n{item['text'].replace(chr(10), ' ').replace('-->', '→').replace('<', '&lt;')}"
                for item in row.transcript
            )
            return HttpResponse(text, content_type="text/vtt; charset=utf-8")
        filename, mime, attachment = "", "", False
        if asset == "guideline":
            filename, mime, attachment = (
                "guideline" + row.guideline_suffix,
                "application/octet-stream",
                True,
            )
        elif asset == "video":
            filename = "video" + row.video_suffix
            mime = {".mov": "video/quicktime", ".mp4": "video/mp4", ".webm": "video/webm"}[
                row.video_suffix
            ]
        elif re.fullmatch(r"clip-\d+", asset) and row.frames and int(asset[5:]) < len(row.segments):
            filename, mime = str(Path(row.frames[0]["file"]).parent / (asset + ".mp4")), "video/mp4"
        elif re.fullmatch(r"frame-\d+", asset) and int(asset[6:]) in {f["id"] for f in row.frames}:
            filename = next(f["file"] for f in row.frames if f["id"] == int(asset[6:]))
            mime = "image/jpeg"
        elif match := re.fullmatch(r"agent-([0-9a-f]{32})-(A\d+)", asset):
            item = next((i for i in row.conversation if i["id"] == match.group(1)), {})
            filename = item.get("sample_files", {}).get(match.group(2), "")
            mime = "image/jpeg"
        path = directory(row.pk) / filename
        if not filename or not path.is_file():
            return JsonResponse({"error": "NOT_FOUND"}, status=404)
        size = path.stat().st_size
        byte_range = request.headers.get("Range")
        if mime.startswith("video/"):
            match = re.fullmatch(r"bytes=(\d*)-(\d*)", byte_range) if byte_range else None
            start, end = 0, size - 1
            if byte_range and match and any(match.groups()):
                left, right = match.groups()
                if left:
                    start, end = int(left), min(int(right), size - 1) if right else size - 1
                else:
                    start = max(0, size - int(right))
            elif byte_range:
                start = size
            if start > end or start >= size:
                response = JsonResponse({"error": "INVALID_RANGE"}, status=416)
                response["Content-Range"] = f"bytes */{size}"
                return response

            async def chunks():
                with path.open("rb") as source:
                    source.seek(start)
                    remaining = end - start + 1
                    while remaining:
                        block = await asyncio.to_thread(source.read, min(256 * 1024, remaining))
                        if not block:
                            break
                        remaining -= len(block)
                        yield block

            response = StreamingHttpResponse(
                chunks(), status=206 if byte_range else 200, content_type=mime
            )
            if byte_range:
                response["Content-Range"] = f"bytes {start}-{end}/{size}"
            response["Content-Length"] = str(end - start + 1)
        else:
            response = FileResponse(
                path.open("rb"),
                as_attachment=attachment,
                filename=row.guideline_name if attachment else filename,
                content_type=mime,
            )
        response["Accept-Ranges"] = "bytes" if mime.startswith("video/") else "none"
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response

    return view


def export_view(side):
    @api(side, ["GET"])
    def view(request, side, review_id, kind):
        row = owned(request, side).get(pk=review_id)
        if kind not in exports.FORMATS:
            return JsonResponse({"error": "NOT_FOUND"}, status=404)
        video = directory(row.pk) / ("video" + row.video_suffix)
        if not row.media and kind in {"fcpxml", "xmeml", "edl", "csv"} and video.is_file():
            try:
                row.media = media.timing(video)
            except ReviewError:
                row.media = media.UNKNOWN_TIMING
            VideoReview.objects.filter(pk=row.pk, media={}).update(media=row.media)
        body = exports.build(
            row,
            kind,
            include_met=request.GET.get("met") == "1",
            start=request.GET.get("start", "").strip(),
        )
        extension, mime = exports.FORMATS[kind]
        stem = re.sub(r"[\\/:*?\"<>|\x00-\x1f]+", "_", row.title).strip(" .") or "review"
        response = HttpResponse(body.encode("utf-8"), content_type=f"{mime}; charset=utf-8")
        response["Content-Disposition"] = content_disposition_header(
            True, f"{stem}-{kind}.{extension}"
        )
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        response["Cache-Control"] = "no-store"
        return response

    return view
