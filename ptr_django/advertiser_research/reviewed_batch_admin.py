"""세션에 묶인 15분 미리보기. 검토 JSON은 영구 보관하지 않는다."""

import hashlib
import uuid
from datetime import datetime

from django.core import signing
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError
from django.template.response import TemplateResponse
from django.utils import timezone

from .reviewed_batches import (
    MAX_UPLOAD,
    preview_manifest,
    read_manifest,
    require_batch_manager,
    save_batch,
)

SALT = "advertiser-reviewed-batch-v1"


def session_binding(request):
    return hashlib.sha256((request.session.session_key or "").encode()).hexdigest()


def reviewed_batch_view(model_admin, request):
    require_batch_manager(request.user)
    prepared, token, results, error = None, "", None, ""
    if request.method == "POST":
        try:
            if request.POST.get("preview"):
                token = request.POST["preview"]
                payload = signing.loads(token, salt=SALT, max_age=900)
                if payload.get("actor") != str(request.user.pk) or payload.get(
                    "session"
                ) != session_binding(request):
                    raise PermissionDenied
                prepared = cache.get(SALT + ":" + payload["id"])
                if not prepared:
                    raise ValidationError(
                        "미리보기가 만료되었습니다. 현재 원문으로 다시 검토해 주세요."
                    )
                if payload.get("deadline") != prepared.get("confirmation_expires_at"):
                    raise ValidationError(
                        "미리보기 확인 정보가 변경되었습니다. 다시 검토해 주세요."
                    )
                if request.POST.get("confirm") != "yes":
                    raise ValidationError("보류 항목을 제외한 초안 저장 대상을 확인해 주세요.")
                results = save_batch(request.user, prepared)
                # Keep this short-lived preview for interrupted/repeated POSTs. Receipt prevents duplicates.
            else:
                upload = request.FILES.get("file")
                if not upload or upload.size > MAX_UPLOAD:
                    raise ValidationError("10MB 이하의 검토 JSON을 선택해 주세요.")
                prepared = preview_manifest(
                    request.user, read_manifest(upload.read(MAX_UPLOAD + 1))
                )
                if prepared["companies"]:
                    preview_id = str(uuid.uuid4())
                    ttl = min(
                        900,
                        int(
                            (
                                datetime.fromisoformat(prepared["confirmation_expires_at"])
                                - timezone.now()
                            ).total_seconds()
                        ),
                    )
                    if ttl <= 0:
                        raise ValidationError(
                            "검토 중 원문이 만료되었습니다. 원문 갱신 후 다시 검토해 주세요."
                        )
                    cache.set(SALT + ":" + preview_id, prepared, timeout=ttl)
                    token = signing.dumps(
                        {
                            "id": preview_id,
                            "actor": str(request.user.pk),
                            "session": session_binding(request),
                            "deadline": prepared["confirmation_expires_at"],
                        },
                        salt=SALT,
                    )
        except (ValidationError, signing.BadSignature, IntegrityError) as exc:
            error = (
                " ".join(exc.messages)
                if isinstance(exc, ValidationError)
                else (
                    "다른 저장과 충돌했거나 미리보기가 만료되었습니다. 목록과 현재 원문을 확인해 다시 검토해 주세요."
                )
            )
    return TemplateResponse(
        request,
        "admin/reviewed_batch.html",
        {
            **model_admin.admin_site.each_context(request),
            "opts": model_admin.model._meta,
            "title": "검토 묶음 초안 저장",
            "prepared": prepared,
            "preview": token,
            "results": results,
            "error": error,
        },
    )
