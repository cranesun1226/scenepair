from django.apps import AppConfig


class AdvertiserResearchConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "advertiser_research"
    verbose_name = "광고주 조사·검수"

    def ready(self):
        from . import official_signals  # noqa: F401
