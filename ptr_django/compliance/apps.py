from django.apps import AppConfig


class ComplianceConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "compliance"
    verbose_name = "사업자·동의·고객지원"

    def ready(self):
        from . import signals  # noqa: F401
