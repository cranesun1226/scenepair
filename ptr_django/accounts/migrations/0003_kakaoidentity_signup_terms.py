from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0002_kakaoattempt_created_at_kakaoidentity_unlinked_at")]

    operations = [
        migrations.AddField(
            model_name="kakaoidentity",
            name="signup_terms",
            field=models.JSONField(default=list, verbose_name="카카오 가입 약관 동의 내역"),
        ),
    ]
