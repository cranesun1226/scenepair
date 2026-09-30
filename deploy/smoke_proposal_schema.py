"""Read-only schema assertions for the isolated production smoke project."""

from django.conf import settings
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
from matching.models import OperatorAlert

assert not settings.SLACK_PROPOSAL_NOTIFICATIONS_ENABLED
assert (
    MigrationRecorder(connection)
    .migration_qs.filter(
        app="matching",
        name="0041_unlinked_pitch_alerts",
    )
    .exists()
)
with connection.cursor() as cursor:
    columns = {
        column.name
        for column in connection.introspection.get_table_description(
            cursor,
            "matching_operatoralert",
        )
    }
assert "offer_id" in columns
# Evaluate the nullable join used by new workers. No writes or external sends.
list(OperatorAlert.objects.select_related("business")[:1])
print("proposal-alert-schema-v1")
