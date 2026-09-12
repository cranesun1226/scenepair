from django.conf import settings
from django.core.checks import Error, register


@register()
def billing_configuration_check(app_configs, **kwargs):
    errors = []
    mode = settings.BILLING_MODE
    provider = settings.BILLING_PROVIDER
    if mode not in {"disabled", "test"}:
        errors.append(Error("BILLING_MODE는 disabled 또는 test만 허용합니다.", id="billing.E001"))
    if provider not in {"fake", "toss"}:
        errors.append(Error("BILLING_PROVIDER는 fake 또는 toss만 허용합니다.", id="billing.E002"))
    if mode == "test" and provider == "fake" and not settings.DEBUG:
        errors.append(Error("fake 결제 공급자는 DEBUG 환경에서만 사용할 수 있습니다.", id="billing.E003"))
    if mode == "test" and provider == "toss":
        required = {
            "TOSS_TEST_CLIENT_KEY": settings.TOSS_TEST_CLIENT_KEY,
            "TOSS_TEST_SECRET_KEY": settings.TOSS_TEST_SECRET_KEY,
            "TOSS_TEST_MID": settings.TOSS_TEST_MID,
            "TOSS_TEST_VARIANT_KEY": settings.TOSS_TEST_VARIANT_KEY,
            "BILLING_ENCRYPTION_KEY": settings.BILLING_ENCRYPTION_KEY,
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            errors.append(Error(f"토스 테스트 설정이 비어 있습니다: {', '.join(missing)}", id="billing.E004"))
        live_markers = [
            settings.TOSS_TEST_CLIENT_KEY.lower().startswith("live_ck_"),
            settings.TOSS_TEST_SECRET_KEY.lower().startswith("live_sk_"),
            "live" in settings.TOSS_TEST_MID.lower(),
            "live" in settings.TOSS_TEST_VARIANT_KEY.lower(),
        ]
        invalid_test_keys = (
            settings.TOSS_TEST_CLIENT_KEY
            and not settings.TOSS_TEST_CLIENT_KEY.startswith(("test_ck_", "test_gck_"))
        ) or (
            settings.TOSS_TEST_SECRET_KEY
            and not settings.TOSS_TEST_SECRET_KEY.startswith(("test_sk_", "test_gsk_"))
        )
        if any(live_markers) or invalid_test_keys:
            errors.append(Error("토스 live 키나 상점은 이 단계에서 사용할 수 없습니다.", id="billing.E005"))
    if settings.BILLING_RETURN_ORIGIN != settings.PUBLIC_SITE_URL:
        errors.append(Error("BILLING_RETURN_ORIGIN은 PUBLIC_SITE_URL과 같아야 합니다.", id="billing.E006"))
    return errors
