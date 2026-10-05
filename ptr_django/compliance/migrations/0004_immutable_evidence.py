from django.db import migrations

SQL = """
CREATE FUNCTION compliance_immutable_history() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'compliance history is append-only';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER compliance_supply_immutable BEFORE UPDATE OR DELETE ON compliance_supplypurchase
    FOR EACH ROW EXECUTE FUNCTION compliance_immutable_history();
CREATE TRIGGER compliance_return_immutable BEFORE UPDATE OR DELETE ON compliance_supplyreturn
    FOR EACH ROW EXECUTE FUNCTION compliance_immutable_history();
CREATE TRIGGER compliance_revision_immutable BEFORE UPDATE OR DELETE ON compliance_legaldocumentrevision
    FOR EACH ROW EXECUTE FUNCTION compliance_immutable_history();
CREATE TRIGGER compliance_acceptance_immutable BEFORE UPDATE ON compliance_legalacceptance
    FOR EACH ROW EXECUTE FUNCTION compliance_immutable_history();
"""
REVERSE = """
DROP TRIGGER compliance_acceptance_immutable ON compliance_legalacceptance;
DROP TRIGGER compliance_revision_immutable ON compliance_legaldocumentrevision;
DROP TRIGGER compliance_return_immutable ON compliance_supplyreturn;
DROP TRIGGER compliance_supply_immutable ON compliance_supplypurchase;
DROP FUNCTION compliance_immutable_history();
"""


class Migration(migrations.Migration):
    dependencies = [("compliance", "0003_legaldocumentrevision_settlementrecord")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
