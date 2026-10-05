import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("matching", "0031_collaboration_discovery_paused_at"),
    ]

    operations = [
        migrations.CreateModel(
            name="ChatPin",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "campaign",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="chat_pins",
                        to="matching.campaign",
                    ),
                ),
                (
                    "offer",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="chat_pins",
                        to="matching.matchoffer",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="chat_pins",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={"verbose_name": "고정 대화", "verbose_name_plural": "고정 대화"},
        ),
        migrations.AddConstraint(
            model_name="chatpin",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(offer__isnull=False, campaign__isnull=True)
                    | models.Q(offer__isnull=True, campaign__isnull=False)
                ),
                name="chat_pin_one_target",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatpin",
            constraint=models.UniqueConstraint(
                condition=models.Q(offer__isnull=False),
                fields=("user", "offer"),
                name="one_chat_pin_per_offer",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatpin",
            constraint=models.UniqueConstraint(
                condition=models.Q(campaign__isnull=False),
                fields=("user", "campaign"),
                name="one_chat_pin_per_campaign",
            ),
        ),
    ]
