from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("compliance", "0004_immutable_evidence")]
    operations = [
        migrations.AddField(
            model_name="releaseapproval",
            name="decision",
            field=models.CharField(
                choices=[
                    ("PENDING", "미확인"),
                    ("SATISFIED", "요건 충족"),
                    ("NOT_SATISFIED", "요건 미충족"),
                ],
                default="PENDING",
                max_length=16,
                verbose_name="확인 결과",
            ),
        )
    ]
