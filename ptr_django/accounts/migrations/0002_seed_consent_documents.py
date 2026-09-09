import hashlib
from datetime import datetime, timezone

from django.db import migrations

DOCUMENTS = {
    "service_terms": (
        "서비스 이용약관",
        """포투런 서비스 이용약관

포투런은 광고주가 제품을 등록하고 운영팀의 검토 결과를 확인할 수 있는 서비스를 제공합니다. 제품 등록만으로 광고가 자동 집행되거나 비용이 청구되지 않습니다.

이용자는 본인이 관리 권한을 가진 제품 정보만 등록해야 하며, 타인의 권리를 침해하거나 불법적인 내용을 제출해서는 안 됩니다. 운영팀은 서비스 안전과 정책 준수를 위해 제품을 검토하거나 이용을 제한할 수 있습니다.

탈퇴 시 계정과 소유 제품은 즉시 비공개 처리되며 개인정보는 공개된 개인정보 처리방침에 따라 정리됩니다.""",
    ),
    "personal_data_collection": (
        "개인정보 수집·이용 동의",
        """수집 항목: 카카오 앱 단위 회원번호, 포투런 표시 이름, 동의 이력, 서비스 이용 기록

이용 목적: 카카오 계정 기반 본인 식별, 광고주 계정 제공, 제품 등록과 진행 상태 관리, 보안 및 장애 대응

보유 기간: 회원 탈퇴 처리 완료 시까지. 탈퇴 수락 후 기본 24시간 안에 개인정보를 정리하며, 연결 해제 및 장애 대응에 필요한 최소 정보는 안내된 제한 기간 동안 별도 보호할 수 있습니다.

동의를 거부할 수 있으나 필수 정보 수집·이용에 동의하지 않으면 광고주 계정을 만들 수 없습니다. 카카오 이메일, 닉네임, 프로필 사진, 전화번호는 수집하지 않습니다.""",
    ),
}


def seed_documents(apps, schema_editor):
    document = apps.get_model("accounts", "ConsentDocument")
    effective_at = datetime(2026, 9, 9, tzinfo=timezone.utc)
    for key, (title, body) in DOCUMENTS.items():
        document.objects.get_or_create(
            key=key,
            version="2026-09-09.v1",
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
        version="2026-09-09.v1", key__in=DOCUMENTS
    ).delete()


class Migration(migrations.Migration):
    dependencies = [("accounts", "0001_initial")]
    operations = [migrations.RunPython(seed_documents, unseed_documents)]
