"""서버 접근 권한을 가진 운영 담당자의 최초 등록·복구·권한 회수 절차."""

import getpass
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.admin_alerts import alerts_ready
from accounts.admin_security import (
    REASON_CODES,
    audit,
    clear_account_limit,
    digest,
    revoke_sessions,
)
from accounts.models import AdminCredential
from accounts.operator_roles import OPERATIONS_MANAGER, OPERATIONS_VIEWER, sync_operator_roles


class Command(BaseCommand):
    help = (
        "운영자 create/enroll/recover/disable/revoke/unlock/role. 인증 비밀은 인자로 받지 않습니다."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "operation",
            choices=["create", "enroll", "recover", "disable", "revoke", "unlock", "role"],
        )
        parser.add_argument("--username", required=True)
        parser.add_argument(
            "--actor", required=True, help="변경을 수행하는 개인별 운영 식별자(비밀·개인정보 금지)"
        )
        parser.add_argument("--reason", required=True, choices=sorted(REASON_CODES))
        parser.add_argument("--role", choices=["viewer", "manager", "emergency"])
        parser.add_argument("--allow-force-withdraw", action="store_true")

    def handle(self, *args, **options):
        operation, username = options["operation"], options["username"]
        if (
            not settings.DEBUG
            and operation in {"create", "enroll", "recover", "role"}
            and not alerts_ready()
        ):
            raise CommandError(
                "먼저 ADMIN_SECURITY_ALERTS_ENABLED·SLACK_BOT_TOKEN·SLACK_SECURITY_CHANNEL_ID를 설정하세요."
            )
        if options["allow_force_withdraw"] and options["role"] != "manager":
            raise CommandError("강제 탈퇴 권한은 manager 역할에만 별도로 부여할 수 있습니다.")
        User = get_user_model()
        token = None
        with transaction.atomic():
            if operation == "create":
                if not options["role"] or User.objects.filter(username=username).exists():
                    raise CommandError(
                        "새 계정명과 --role을 지정하세요. 기존 회원을 운영자로 전환하지 않습니다."
                    )
                user = User(username=username, is_staff=True, is_active=True)
                password = getpass.getpass("운영자 초기 비밀번호: ")
                if password != getpass.getpass("비밀번호 확인: "):
                    raise CommandError("비밀번호가 일치하지 않습니다.")
                try:
                    validate_password(password, user)
                    if len(password) < 14:
                        raise ValidationError("운영자 비밀번호는 14자 이상으로 설정하세요.")
                except ValidationError as exc:
                    raise CommandError(" ".join(exc.messages)) from None
                user.set_password(password)
                user.save()
                credential = AdminCredential.objects.create(user=user)
                created_event = audit(
                    "operator_created",
                    subject=user.pk,
                    reason=options["reason"],
                    resource="server-command",
                )
                created_event.actor_key = digest("cli-actor", options["actor"])
                created_event.save(update_fields=["actor_key"])
            else:
                try:
                    user = User.objects.select_for_update().get(username=username, is_staff=True)
                except User.DoesNotExist:
                    raise CommandError("운영자 계정을 찾을 수 없습니다.") from None
                credential, _ = AdminCredential.objects.get_or_create(user=user)
                credential = AdminCredential.objects.select_for_update().get(pk=credential.pk)
            if operation in {"create", "role"}:
                if not options["role"]:
                    raise CommandError("--role을 지정하세요.")
                sync_operator_roles(using="default")
                user.groups.clear()
                user.user_permissions.clear()
                user.is_superuser = options["role"] == "emergency"
                credential.emergency = user.is_superuser
                if not user.is_superuser:
                    user.groups.add(
                        Group.objects.get(
                            name=OPERATIONS_MANAGER
                            if options["role"] == "manager"
                            else OPERATIONS_VIEWER
                        )
                    )
                if options["allow_force_withdraw"]:
                    user.user_permissions.add(
                        Permission.objects.get(
                            content_type__app_label="accounts", codename="force_withdraw_member"
                        )
                    )
                user.save(update_fields=["is_superuser"])
            if operation in {"create", "enroll", "recover"}:
                if operation == "enroll" and credential.confirmed_at:
                    raise CommandError("이미 등록된 MFA는 recover 절차로 재등록하세요.")
                token = secrets.token_urlsafe(32)
                credential.secret = ""
                credential.confirmed_at = None
                credential.last_step = -1
                credential.recovery_hashes = []
                credential.enrollment_hash = digest("enroll", token)
                credential.enrollment_expires_at = timezone.now() + timedelta(minutes=30)
            if operation == "disable":
                user.is_active = False
                user.save(update_fields=["is_active"])
            credential.save()
            event = {
                "create": "enrollment_issued",
                "enroll": "enrollment_issued",
                "recover": "mfa_reset",
                "disable": "operator_disabled",
                "role": "privileges_changed",
                "unlock": "auth_unlocked",
                "revoke": "sessions_revoked",
            }[operation]
            # audit의 actor_key는 입력 원문을 보관하지 않고 CLI 담당자를 구별한다.
            record = audit(
                event, subject=user.pk, reason=options["reason"], resource="server-command"
            )
            record.actor_key = digest("cli-actor", options["actor"])
            record.save(update_fields=["actor_key"])
            revoke_sessions(user, reason=options["reason"])
            if operation == "unlock":
                clear_account_limit(username)
        self.stdout.write("운영자 보안 변경 완료. 기존 세션은 만료되었습니다.")
        if token:
            self.stdout.write(
                "30분 이내 사용할 MFA 등록 코드입니다. 계정 비밀번호와 다른 안전한 경로로 전달하세요. 로그에 보관하지 마세요."
            )
            self.stdout.write(token)
