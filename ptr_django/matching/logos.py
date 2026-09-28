"""검증된 광고주 로고만 정규화해 제공한다."""

import io
import uuid
import warnings

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.utils.http import quote_etag
from django.views.decorators.http import require_GET, require_POST

from .models import BusinessAccount, BusinessLogo, CompanyDirectoryLogo
from .services import log
from .views import require_console_access, require_verified_business, surface_api


def logo_url(business, side="creator"):
    entry = getattr(business, "directory_entry", None)
    if entry:
        from .advertisers import logo_url as advertiser_logo_url

        return advertiser_logo_url(entry, side)
    logo = getattr(business, "logo", None)
    if not logo:
        return None
    return (
        f"/api/{'business' if side == 'business' else 'matching'}/logos/{logo.pk}/?v={logo.version}"
    )


def normalize_logo(upload):
    from PIL import Image, ImageOps, UnidentifiedImageError

    if not upload or not upload.size or upload.size > 2 * 1024 * 1024:
        raise ValidationError("2MB 이하의 PNG·JPEG·WebP 로고를 선택해 주세요.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(upload) as source:
                if (
                    source.format not in {"PNG", "JPEG", "WEBP"}
                    or getattr(source, "is_animated", False)
                    or max(source.size) > 4096
                ):
                    raise ValidationError(
                        "가로·세로 4096px 이하의 정적 PNG·JPEG·WebP 이미지를 선택해 주세요."
                    )
                source.load()
                picture = ImageOps.exif_transpose(source).convert("RGBA")
                picture.thumbnail((256, 256), Image.Resampling.LANCZOS)
                # 새 픽셀 이미지에 복사해 EXIF·ICC·입력 메타데이터를 모두 제거한다.
                clean = Image.new("RGBA", picture.size)
                clean.paste(picture)
                output = io.BytesIO()
                clean.save(output, format="WEBP", lossless=True)
                return output.getvalue()
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        raise ValidationError("이미지 파일 내용을 확인해 주세요.") from None


@surface_api("business")
@require_POST
@transaction.atomic
def save_logo(request):
    business = require_verified_business(request.user)
    content = normalize_logo(request.FILES.get("file"))
    BusinessLogo.objects.update_or_create(
        business=business, defaults={"content": content, "version": uuid.uuid4()}
    )
    from .directory_services import ensure_business_advertiser

    entry = ensure_business_advertiser(business)
    CompanyDirectoryLogo.objects.update_or_create(
        entry=entry, defaults={"content": content, "version": uuid.uuid4()}
    )
    business = BusinessAccount.objects.select_related("logo", "directory_entry__logo").get(
        pk=business.pk
    )
    log(request.user, "광고주 로고 변경", business=business)
    return JsonResponse({"logo_url": logo_url(business, "business")})


@surface_api("business")
@require_POST
@transaction.atomic
def delete_logo(request):
    business = require_verified_business(request.user)
    BusinessLogo.objects.filter(business=business).delete()
    CompanyDirectoryLogo.objects.filter(entry__linked_business=business).delete()
    log(request.user, "광고주 로고 삭제", business=business)
    return JsonResponse({"logo_url": None})


def image_view(side):
    @surface_api(side, cache_control="private, no-cache")
    @require_GET
    def view(request, logo_id):
        require_console_access(request.user, side)
        logo = BusinessLogo.objects.select_related("business").get(
            pk=logo_id,
            business__directory_registered_at__isnull=False,
            business__user__is_active=True,
        )
        etag = quote_etag(str(logo.version))
        response = (
            HttpResponse(status=304)
            if request.headers.get("If-None-Match") == etag
            else HttpResponse(bytes(logo.content), content_type="image/webp")
        )
        response["ETag"] = etag
        response["X-Content-Type-Options"] = "nosniff"
        return response

    return view
