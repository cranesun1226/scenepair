"""Read-only schema assertions for the isolated production smoke project."""

from django.conf import settings
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
from matching.models import CompanyLogoCandidate, CompanyLogoReview, OperatorAlert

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
applied = MigrationRecorder(connection).applied_migrations()
assert ("matching", "0043_company_logo_candidates") in applied
assert "matching_companylogocandidate" in connection.introspection.table_names()
list(CompanyLogoCandidate.objects.select_related("entry", "reviewed_by")[:1])
list(CompanyLogoReview.objects.select_related("candidate")[:1])
if ("matching", "0040_advertiser_contract") not in applied:
    assert ("matching", "0042_operator_alert_merge") not in applied
    assert ("matching", "0044_logo_candidate_merge") not in applied
    assert "matching_campaign" in connection.introspection.table_names()
else:
    assert ("matching", "0044_logo_candidate_merge") in applied
    assert "matching_campaign" not in connection.introspection.table_names()
print("proposal-alert-schema-v1")
print("logo-candidate-schema-v1")
