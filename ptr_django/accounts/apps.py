from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "accounts"
    verbose_name = "회원·인증"

    def ready(self):
        from django.db.models.signals import post_migrate

        from .operator_roles import sync_operator_roles

        post_migrate.connect(
            sync_operator_roles,
            dispatch_uid="accounts.sync_operator_roles",
            weak=False,
        )

