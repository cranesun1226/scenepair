# 광고주 계정 분리. 이메일 정규화 → 부분 유일 제약 → 겸업 분할 순서로
# 진행한다. 데이터 단계는 정방향 전용이며 롤백은 배포 전 백업 복원이 정식 경로다.

from django.conf import settings
from django.db import migrations, models

from matching.role_split import prepare_login_emails, split_dual_users


def apply_prepare(apps, schema_editor):
    for note in prepare_login_emails(apps):
        print(note)


def apply_split(apps, schema_editor):
    for note in split_dual_users(apps):
        print(note)


class Migration(migrations.Migration):
    dependencies = [
        ("matching", "0023_businessauthattempt"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(apply_prepare, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="businessaccount",
            constraint=models.UniqueConstraint(
                condition=models.Q(("login_email", ""), _negated=True),
                fields=("login_email",),
                name="one_business_per_login_email",
            ),
        ),
        migrations.RunPython(apply_split, migrations.RunPython.noop),
    ]
