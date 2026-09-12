from django.apps import AppConfig


class BillingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "billing"
    verbose_name = "테스트 광고비"

    def ready(self):
        from . import checks  # noqa: F401
