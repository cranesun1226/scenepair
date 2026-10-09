"""Run checks at one deployment boundary without restarting Django for each check."""

import io

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "배포 전 또는 마이그레이션 직후의 기존 검사들을 한 프로세스에서 실행합니다."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("phase", choices=("preflight", "migrated"))

    def contract(self, name, expected, **options):
        output = io.StringIO()
        call_command(name, stdout=output, **options)
        if output.getvalue().strip() != expected:
            raise CommandError("배포 검사 계약이 일치하지 않습니다: " + name)

    def handle(self, *args, **options):
        if options["phase"] == "preflight":
            call_command("check", deploy=True, fail_level="WARNING", stdout=self.stdout)
            call_command("unified_auth_check", stdout=self.stdout)
            call_command("automatic_collection_check", stdout=self.stdout)
            self.contract("official_source_check", "official-review-v5", compatible=True)
        else:
            call_command("unified_auth_check", stdout=self.stdout)
            self.contract(
                "official_source_check", "official-review-schema-v3", schema_compatible=True
            )
            call_command("automatic_collection_check", schema_compatible=True, stdout=self.stdout)
            call_command(
                "business_readiness_check",
                gate_if_live=True,
                record_advertising=True,
                stdout=self.stdout,
            )
        self.stdout.write("배포 검사 완료: " + options["phase"])
