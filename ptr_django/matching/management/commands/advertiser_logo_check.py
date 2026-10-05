"""Read-only integrity capability and migration/backfill visibility."""

import json

from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder

from matching.models import (
    BusinessAccount,
    BusinessLogo,
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
)

TRIGGERS = {
    "business_logo_policy",
    "directory_logo_policy",
    "business_logo_bytes",
    "directory_logo_bytes",
    "business_logo_completion",
    "directory_logo_completion",
    "business_logo_presence",
    "directory_logo_presence",
    "business_logo_parent",
    "directory_logo_parent",
    "advertiser_logo_user",
}
DEFERRED = {
    "business_logo_completion",
    "directory_logo_completion",
    "business_logo_presence",
    "directory_logo_presence",
    "advertiser_logo_user",
}


class Command(BaseCommand):
    help = (
        "로고 필수 코드·DB 관문과 기존 보완 대상을 읽기 전용 검사합니다. 권리 승인 판정은 아닙니다."
    )

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--compatible", action="store_true")
        group.add_argument("--schema-compatible", action="store_true")
        group.add_argument("--backfill-status", action="store_true")

    def handle(self, *args, **options):
        if options["compatible"]:
            self.stdout.write("advertiser-logo-required-v1")
            return
        if options["schema_compatible"]:
            if (
                connection.vendor != "postgresql"
                or not MigrationRecorder(connection)
                .migration_qs.filter(app="matching", name="0046_required_advertiser_logos")
                .exists()
            ):
                raise CommandError("로고 필수 마이그레이션이 확인되지 않았습니다.")
            with connection.cursor() as cursor:
                for model in [
                    BusinessAccount,
                    BusinessLogo,
                    CompanyDirectoryEntry,
                    CompanyDirectoryLogo,
                ]:
                    columns = {
                        column.name
                        for column in connection.introspection.get_table_description(
                            cursor, model._meta.db_table
                        )
                    }
                    if not {field.column for field in model._meta.local_fields}.issubset(columns):
                        raise CommandError("로고 필수 컬럼이 확인되지 않았습니다.")
                cursor.execute(
                    "SELECT tgname, tgdeferrable, tginitdeferred FROM pg_trigger WHERE NOT tgisinternal AND tgenabled='O' AND tgrelid IN ('matching_businessaccount'::regclass, 'matching_businesslogo'::regclass, 'matching_companydirectoryentry'::regclass, 'matching_companydirectorylogo'::regclass, 'auth_user'::regclass)"
                )
                enabled = {
                    name: deferred and initially for name, deferred, initially in cursor.fetchall()
                }
                from matching.logo_integrity import validation_key

                cursor.execute("SELECT key FROM matching_logo_validation_key WHERE singleton")
                row = cursor.fetchone()
                if not row or bytes(row[0]) != validation_key():
                    raise CommandError(
                        "로고 검증 키가 현재 앱과 다릅니다. 승인된 키 전환이 필요합니다."
                    )
                if not TRIGGERS.issubset(enabled) or not all(
                    enabled.get(name) for name in DEFERRED
                ):
                    raise CommandError("로고 필수 DB 관문이 비활성화되었거나 누락됐습니다.")
            self.stdout.write("advertiser-logo-schema-v1")
            return
        self.stdout.write(
            json.dumps(
                {
                    "business_legacy_missing": BusinessAccount.objects.filter(
                        logo_required=False, logo__isnull=True
                    ).count(),
                    "directory_legacy_missing": CompanyDirectoryEntry.objects.filter(
                        logo_required=False, logo__isnull=True
                    ).count(),
                    "published_legacy_missing": CompanyDirectoryEntry.objects.filter(
                        logo_required=False, logo__isnull=True, status="PUBLISHED"
                    ).count(),
                    "new_completed_missing": BusinessAccount.objects.filter(
                        logo_required=True,
                        logo_registration_completed=True,
                        logo__isnull=True,
                        user__is_active=True,
                    ).count(),
                    "new_public_missing": CompanyDirectoryEntry.objects.filter(
                        logo_required=True, logo__isnull=True, status="PUBLISHED"
                    ).count(),
                    "rights_review": "Separate owner declaration or official source/use-context review required; no automatic clearance.",
                },
                ensure_ascii=False,
            )
        )
