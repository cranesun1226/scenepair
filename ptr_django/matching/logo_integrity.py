"""Image integrity is separate from brand identity and permission review."""
import hashlib
import hmac
import io
import json
import warnings

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils.crypto import salted_hmac
from PIL import Image, UnidentifiedImageError

LOGO_REQUIRED = "광고주 기업 로고를 등록해 주세요. 로고는 삭제 대신 교체할 수 있습니다."


def validate_stored_logo(content):
    content = bytes(content or b"")
    if not content or len(content) > 2 * 1024 * 1024:
        raise ValidationError(LOGO_REQUIRED)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as image:
                if image.format != "WEBP" or getattr(image, "is_animated", False) or max(image.size) > 256:
                    raise ValidationError("정규화된 정적 WebP 로고가 필요합니다.")
                image.load()
                if image.convert("RGBA").getchannel("A").getbbox() is None:
                    raise ValidationError("보이는 기업 로고가 필요합니다.")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ValidationError("로고 이미지 내용을 확인해 주세요.") from None
    return hashlib.sha256(content).hexdigest()


def registration_payload(request):
    if request.content_type == "multipart/form-data":
        try:
            data = json.loads(request.POST.get("payload", "{}"))
        except (ValueError, TypeError):
            raise ValidationError("광고주 신청 정보를 확인해 주세요.") from None
        if not isinstance(data, dict):
            raise ValidationError("광고주 신청 정보를 확인해 주세요.")
        return data
    from creators.views import body
    return body(request)


def owner_upload(request, data):
    from .logos import normalize_logo
    if data.get("logo_authority_confirmed") is not True:
        raise ValidationError("기업 로고를 사용할 권한이 있는지 확인해 주세요.")
    upload = request.FILES.get("file")
    if not upload:
        raise ValidationError(LOGO_REQUIRED)
    return normalize_logo(upload)


@transaction.atomic
def require_business_logo(business):
    from .models import BusinessAccount, BusinessLogo
    BusinessAccount.objects.select_for_update().get(pk=business.pk)
    logo = BusinessLogo.objects.filter(business=business).first()
    if not logo:
        raise ValidationError(LOGO_REQUIRED)
    validate_stored_logo(logo.content)
    return logo


def validated_upload(content):
    """Internal adapters must explicitly declare the actual decoded image MIME."""
    return SimpleUploadedFile("logo.webp", bytes(content), content_type="image/webp")


def record_owner_declaration(actor, logo):
    from .models import OperationLog
    OperationLog.objects.create(actor=actor, business=logo.business,
        action="기업 로고 사용 권한 자가 확인",
        reason=f"OWNER_DECLARED · 표시 권한을 보유한다고 업로더가 직접 확인 · version={logo.version} · sha256={logo.content_sha256} · 공식 인증 또는 제3자 허가 판정 아님")


def validation_key():
    # Purpose-specific derived key; never store the Django master secret in DB.
    return salted_hmac("matching.logo.validation.key.v1", "decoder-seal", algorithm="sha256").digest()


def validation_seal(table, parent_id, version, digest):
    payload = f"{table}|{parent_id}|{version}|{digest}".encode()
    return hmac.new(validation_key(), payload, hashlib.sha256).hexdigest()
