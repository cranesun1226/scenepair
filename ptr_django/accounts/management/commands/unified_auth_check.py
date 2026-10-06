"""Check the authentication contract without exposing member identifiers."""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from accounts.models import EmailIdentity
from matching.models import BusinessAccount


def identity_required():
    tables = connection.introspection.table_names()
    if EmailIdentity._meta.db_table not in tables:
        return False
    return (
        EmailIdentity.objects.exists()
        or BusinessAccount.objects.filter(user__kakaoidentity__isnull=False).exists()
    )


class Command(BaseCommand):
    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group()
        group.add_argument("--compatible", action="store_true")
        group.add_argument("--enabled", action="store_true")
        group.add_argument("--state", action="store_true")

    def handle(self, *args, **options):
        if options["enabled"]:
            self.stdout.write("enabled" if settings.UNIFIED_AUTH_ENABLED else "disabled")
            return
        if options["compatible"]:
            if not settings.UNIFIED_AUTH_ENABLED:
                raise CommandError("통합 인증 런타임이 비활성화되어 있습니다.")
            self.stdout.write("unified-auth-v1")
            return
        required = identity_required()
        if options["state"]:
            self.stdout.write("required" if required else "empty")
            return
        if required and not settings.UNIFIED_AUTH_ENABLED:
            raise CommandError("통합 인증 계정이 있어 인증 기능을 비활성화할 수 없습니다.")
        self.stdout.write("unified-auth-ready-v1")
