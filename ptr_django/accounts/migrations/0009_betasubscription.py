import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0008_entrylimit_consoleticket_emailidentity_entryattempt_and_more")
    ]

    operations = [
        migrations.CreateModel(
            name="BetaSubscription",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "email",
                    models.EmailField(max_length=254, unique=True, verbose_name="알림 이메일"),
                ),
                ("consent_version", models.CharField(max_length=20, verbose_name="동의 문구 버전")),
                (
                    "created_at",
                    models.DateTimeField(
                        default=django.utils.timezone.now, verbose_name="신청 시각"
                    ),
                ),
                ("expires_at", models.DateTimeField(db_index=True, verbose_name="보관 종료")),
            ],
            options={
                "verbose_name": "베타 출시 알림 신청",
                "verbose_name_plural": "베타 출시 알림 신청",
            },
        )
    ]
