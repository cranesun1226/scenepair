from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("matching", "0029_enable_pg_stat_statements")]

    operations = [
        migrations.AddField(
            model_name="businessaccount",
            name="pending_website",
            field=models.URLField(blank=True, verbose_name="검수 대기 사이트"),
        ),
    ]
