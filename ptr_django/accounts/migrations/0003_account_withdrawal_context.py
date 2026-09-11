import hashlib
from datetime import datetime, timezone

from django.db import migrations, models

DOCUMENTS = {
    "service_terms": (
        "서비스 이용약관",
        """포투런 서비스 이용약관

포투런은 광고주가 제품을 등록하고 운영팀의 검토 결과를 확인할 수 있는 서비스를 제공합니다. 제품 등록만으로 광고가 자동 집행되거나 비용이 청구되지 않습니다.

이용자는 본인이 관리 권한을 가진 제품 정보만 등록해야 하며, 타인의 권리를 침해하거나 불법적인 내용을 제출해서는 안 됩니다. 운영팀은 서비스 안전과 정책 준수를 위해 제품을 검토하거나 이용을 제한할 수 있습니다.

포투런 탈퇴 요청이 수락되거나 카카오계정 탈퇴가 확인되면 계정 이용과 소유 제품 공개를 즉시 중지하고 개인정보를 기본 24시간 안에 정리합니다. 진행 중인 외부 광고의 중지 확인은 별도로 진행할 수 있으나 계정 탈퇴 접수나 개인정보 정리를 지연시키지 않습니다.

데이터 정리 완료 뒤 같은 카카오 계정으로 다시 가입할 수 있습니다. 안전한 삭제 확인에 최대 24시간이 더 걸릴 수 있으며, 재가입은 새 계정으로 처리되어 이전 제품과 이용 기록이 복구되지 않습니다.""",
    ),
    "personal_data_collection": (
        "개인정보 수집·이용 동의",
        """수집 항목: 카카오 앱 단위 회원번호, 포투런 표시 이름, 동의 이력, 서비스 이용 기록

이용 목적: 카카오 계정 기반 본인 식별, 광고주 계정 제공, 제품 등록과 진행 상태 관리, 보안 및 장애 대응

보유 기간: 회원 탈퇴 처리 완료 시까지. 포투런 탈퇴 수락 또는 카카오계정 탈퇴 확인 후 기본 24시간 안에 개인정보를 정리합니다. 삭제 작업의 경합과 재실행을 막기 위한 카카오 회원번호의 일방향 확인값은 데이터 정리 완료 후 최대 24시간 동안 제한 보관할 수 있습니다.

카카오 서비스 연결만 해제한 경우에는 기존 계정 보호를 위해 이용을 중지하고 같은 카카오 계정의 재연결을 최대 30일 동안 기다립니다. 카카오계정 탈퇴는 포투런 탈퇴로 처리합니다.

동의를 거부할 수 있으나 필수 정보 수집·이용에 동의하지 않으면 광고주 계정을 만들 수 없습니다. 카카오 이메일, 닉네임, 프로필 사진, 전화번호는 수집하지 않습니다.""",
    ),
}


def seed_documents(apps, schema_editor):
    document = apps.get_model("accounts", "ConsentDocument")
    effective_at = datetime(2026, 9, 11, tzinfo=timezone.utc)
    for key, (title, body) in DOCUMENTS.items():
        document.objects.get_or_create(
            key=key,
            version="2026-09-11.v2",
            defaults={
                "title": title,
                "body": body,
                "body_sha256": hashlib.sha256(body.encode()).hexdigest(),
                "effective_at": effective_at,
                "requires_acceptance": True,
            },
        )


def unseed_documents(apps, schema_editor):
    apps.get_model("accounts", "ConsentDocument").objects.filter(
        version="2026-09-11.v2", key__in=DOCUMENTS
    ).delete()


class Migration(migrations.Migration):
    dependencies = [("accounts", "0002_seed_consent_documents")]

    operations = [
        migrations.AddField(
            model_name="accountprofile",
            name="withdrawal_cleanup_due_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="accountprofile",
            name="withdrawal_reason",
            field=models.CharField(
                blank=True,
                choices=[
                    ("USER_REQUESTED", "사용자 탈퇴 요청"),
                    ("KAKAO_ACCOUNT_DELETED", "카카오 계정 탈퇴"),
                    ("KAKAO_ACCOUNT_FORCED_DELETED", "카카오 계정 강제 탈퇴"),
                    ("SIGNUP_CANCELLED", "가입 취소"),
                    ("KAKAO_INCOMPLETE_SIGNUP", "카카오 가입 미완료 정리"),
                    ("SIGNUP_EXPIRED", "가입 유효기간 만료"),
                    ("RECONNECT_EXPIRED", "재연결 유효기간 만료"),
                ],
                max_length=40,
            ),
        ),
        migrations.RunPython(seed_documents, unseed_documents),
    ]
