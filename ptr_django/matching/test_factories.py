"""거래 회귀 검사에 사용하는 가입·승인 광고주의 공통 기업 프로필."""

from .directory_services import ensure_business_advertiser


def advertiser_for(business):
    from compliance.test_factories import verified

    verified(business)
    if not business.website:
        business.website = f"https://brand-{business.pk}.example.test"
        business.save(update_fields=["website"])
    return ensure_business_advertiser(business)


def synthetic_logo_content():
    """Synthetic test image only; never used by application/production backfill."""
    import io

    from PIL import Image

    output = io.BytesIO()
    Image.new("RGB", (32, 16), "navy").save(output, "WEBP", lossless=True)
    return output.getvalue()


def business_logo(business):
    from .models import BusinessLogo

    return BusinessLogo.objects.get_or_create(
        business=business, defaults={"content": synthetic_logo_content()}
    )[0]


def directory_logo(entry):
    from .models import CompanyDirectoryLogo

    return CompanyDirectoryLogo.objects.get_or_create(
        entry=entry, defaults={"content": synthetic_logo_content()}
    )[0]
