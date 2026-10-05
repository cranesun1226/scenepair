from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from compliance.content import POLICY_HASH
from compliance.services import readiness_issues


class Command(BaseCommand):
    help = "실결제 활성화 조건과 증빙을 점검합니다. 승인이나 신고를 자동 생성하지 않습니다."

    def add_arguments(self, parser):
        parser.add_argument("--gate", action="store_true")
        parser.add_argument("--record-advertising", action="store_true")
        parser.add_argument("--gate-if-live", action="store_true")

    def handle(self, *args, **options):
        if options["record_advertising"]:
            from compliance.retention import archive_advertising

            archive_advertising()
        issues = readiness_issues()
        self.stdout.write("현재 문서 지문: " + POLICY_HASH)
        for issue in issues:
            self.stdout.write("미완료: " + issue)
        enforce = (
            options["gate"]
            or options["gate_if_live"]
            and settings.TOSS_MODE == "live"
            and settings.PAYMENTS_WRITE_ENABLED
        )
        if enforce and issues:
            raise CommandError("실결제 조건이 충족되지 않았습니다.")
        if enforce:
            from django.core.management import call_command

            call_command("admin_security_check", gate=True)
        self.stdout.write("신규 실결제 차단 유지" if issues else "실결제 출시 조건 확인 완료")
