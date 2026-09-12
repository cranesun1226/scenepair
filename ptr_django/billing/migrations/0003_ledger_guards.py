from django.db import migrations

CREATE_SQL = r"""
CREATE OR REPLACE FUNCTION billing_check_ledger_transaction() RETURNS trigger AS $$
DECLARE
    target_id uuid;
    entry_count integer;
    entry_sum bigint;
    invalid_count integer;
BEGIN
    target_id := COALESCE(NEW.transaction_id, OLD.transaction_id);
    SELECT COUNT(*), COALESCE(SUM(e.delta), 0), COUNT(*) FILTER (
        WHERE a.mode <> t.mode OR a.currency <> t.currency
           OR (a.kind = 'pg_clearing' AND e.lot_id IS NOT NULL)
           OR (a.kind <> 'pg_clearing' AND e.lot_id IS NULL)
           OR (e.lot_id IS NOT NULL AND (l.mode <> t.mode OR l.currency <> t.currency OR l.advertiser_id IS DISTINCT FROM a.advertiser_id))
    )
    INTO entry_count, entry_sum, invalid_count
    FROM billing_ledgerentry e
    JOIN billing_ledgertransaction t ON t.id = e.transaction_id
    JOIN billing_ledgeraccount a ON a.id = e.account_id
    LEFT JOIN billing_fundlot l ON l.id = e.lot_id
    WHERE e.transaction_id = target_id;
    IF entry_count < 2 OR entry_sum <> 0 OR invalid_count <> 0 THEN
        RAISE EXCEPTION 'invalid balanced ledger transaction %%', target_id;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER billing_ledger_transaction_balanced
AFTER INSERT ON billing_ledgerentry
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION billing_check_ledger_transaction();

CREATE OR REPLACE FUNCTION billing_check_account_balance() RETURNS trigger AS $$
DECLARE
    target_id uuid;
    cached bigint;
    calculated bigint;
BEGIN
    IF TG_TABLE_NAME = 'billing_ledgeraccount' THEN
        target_id := COALESCE(NEW.id, OLD.id);
    ELSE
        target_id := COALESCE(NEW.account_id, OLD.account_id);
    END IF;
    SELECT balance INTO cached FROM billing_ledgeraccount WHERE id = target_id;
    IF cached IS NULL THEN RETURN NULL; END IF;
    SELECT COALESCE(SUM(delta), 0) INTO calculated FROM billing_ledgerentry WHERE account_id = target_id;
    IF cached <> calculated THEN
        RAISE EXCEPTION 'ledger account balance mismatch %%', target_id;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER billing_ledger_entry_balance_cache
AFTER INSERT ON billing_ledgerentry
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION billing_check_account_balance();

CREATE CONSTRAINT TRIGGER billing_ledger_account_balance_cache
AFTER INSERT OR UPDATE OF balance ON billing_ledgeraccount
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION billing_check_account_balance();

CREATE OR REPLACE FUNCTION billing_prevent_ledger_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'posted ledger rows are immutable';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER billing_no_entry_mutation
BEFORE UPDATE OR DELETE ON billing_ledgerentry
FOR EACH ROW EXECUTE FUNCTION billing_prevent_ledger_mutation();

CREATE OR REPLACE FUNCTION billing_prevent_transaction_mutation() RETURNS trigger AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM billing_ledgerentry WHERE transaction_id = OLD.id) THEN
        RAISE EXCEPTION 'posted ledger transactions are immutable';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER billing_no_transaction_mutation
BEFORE UPDATE OR DELETE ON billing_ledgertransaction
FOR EACH ROW EXECUTE FUNCTION billing_prevent_transaction_mutation();
"""

DROP_SQL = r"""
DROP TRIGGER IF EXISTS billing_no_transaction_mutation ON billing_ledgertransaction;
DROP FUNCTION IF EXISTS billing_prevent_transaction_mutation();
DROP TRIGGER IF EXISTS billing_no_entry_mutation ON billing_ledgerentry;
DROP FUNCTION IF EXISTS billing_prevent_ledger_mutation();
DROP TRIGGER IF EXISTS billing_ledger_account_balance_cache ON billing_ledgeraccount;
DROP TRIGGER IF EXISTS billing_ledger_entry_balance_cache ON billing_ledgerentry;
DROP FUNCTION IF EXISTS billing_check_account_balance();
DROP TRIGGER IF EXISTS billing_ledger_transaction_balanced ON billing_ledgerentry;
DROP FUNCTION IF EXISTS billing_check_ledger_transaction();
"""


def create_guards(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(CREATE_SQL)


def drop_guards(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(DROP_SQL)


class Migration(migrations.Migration):
    dependencies = [("billing", "0002_initial")]
    operations = [migrations.RunPython(create_guards, drop_guards)]
