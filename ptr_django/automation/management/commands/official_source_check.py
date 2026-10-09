import io

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder

from automation.models import (
    AutomaticBrand,
    AutomaticDecision,
    AutomaticEvidence,
    AutomaticIdentityAnchor,
    AutomaticObservation,
    AutomaticSchedule,
    OfficialSourceCandidate,
    OfficialSourceReview,
)
from matching.models import CompanyAdvertisingEvidence, CompanyIdentityHandoffReview


class Command(BaseCommand):
    help = "공식 검수 코드/스키마 계약을 읽기 전용 검사합니다. 공개·권리자 승인 표식이 아닙니다."

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--compatible", action="store_true")
        group.add_argument("--schema-compatible", action="store_true")

    def handle(self, *args, **options):
        if options["compatible"]:
            # Pre-migration code contract; schema is checked separately afterwards.
            self.stdout.write("official-review-v5")
            return
        recorder = MigrationRecorder(connection)
        if (
            not recorder.has_table()
            or not recorder.migration_qs.filter(
                app="advertiser_research",
                name="0004_officialsourcecandidate_officialsourcereview_and_more",
            ).exists()
        ):
            raise CommandError("공식 검수 확장 마이그레이션이 확인되지 않았습니다.")
        if not recorder.migration_qs.filter(
            app="advertiser_research", name="0007_automatic_decision_audit"
        ).exists():
            raise CommandError("자동 광고 근거·판정 감사 마이그레이션이 확인되지 않았습니다.")
        if not recorder.migration_qs.filter(
            app="advertiser_research", name="0010_youtube_advertiser_sources"
        ).exists():
            raise CommandError("YouTube advertiser source migration is required.")
        if not recorder.migration_qs.filter(
            app="matching", name="0054_reviewed_youtube_signup_handoff"
        ).exists():
            raise CommandError("영상 광고주 가입 인계 확장 마이그레이션이 필요합니다.")
        with connection.cursor() as cursor:
            tables = set(connection.introspection.table_names(cursor))
            for model in (
                OfficialSourceCandidate,
                OfficialSourceReview,
                AutomaticBrand,
                AutomaticEvidence,
                AutomaticIdentityAnchor,
                CompanyIdentityHandoffReview,
                CompanyAdvertisingEvidence,
                AutomaticDecision,
                AutomaticObservation,
                AutomaticSchedule,
            ):
                table = model._meta.db_table
                if table not in tables:
                    raise CommandError("공식 검수 테이블이 확인되지 않았습니다.")
                columns = {
                    column.name
                    for column in connection.introspection.get_table_description(cursor, table)
                }
                if not {field.column for field in model._meta.local_fields}.issubset(columns):
                    raise CommandError("공식 검수 컬럼이 확인되지 않았습니다.")
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT tgname, tgdeferrable, tginitdeferred FROM pg_trigger "
                "WHERE NOT tgisinternal AND tgenabled='O' AND tgrelid IN "
                "('matching_companyidentityhandoffreview'::regclass, 'matching_companydirectoryentry'::regclass)"
            )
            enabled = {
                name: deferred and initially for name, deferred, initially in cursor.fetchall()
            }
            required = {
                "identity_handoff_intake",
                "identity_handoff_immutable",
                "identity_handoff_completion",
                "identity_handoff_review_completion",
            }
            if not required.issubset(enabled) or not all(
                enabled.get(name)
                for name in ("identity_handoff_completion", "identity_handoff_review_completion")
            ):
                raise CommandError("영상 광고주 가입 인계 DB 보호가 없거나 비활성화됐습니다.")
        call_command("advertiser_logo_check", schema_compatible=True, stdout=io.StringIO())
        self.stdout.write("official-review-schema-v3")
