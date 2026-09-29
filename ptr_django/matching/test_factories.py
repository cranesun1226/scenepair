"""거래 회귀 검사에 사용하는 가입·승인 광고주의 공통 기업 프로필."""

from .directory_services import ensure_business_advertiser


def advertiser_for(business):
    from compliance.test_factories import verified
    verified(business)
    if not business.website:
        business.website = f"https://brand-{business.pk}.example.test"
        business.save(update_fields=["website"])
    return ensure_business_advertiser(business)
