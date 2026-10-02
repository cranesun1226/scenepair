"""Expand first; preserve exact old missing-logo rows, enforce new completions."""
from django.db import migrations, models

SQL = r"""
UPDATE matching_businesslogo SET content_sha256 = encode(sha256(content), 'hex');
UPDATE matching_companydirectorylogo SET content_sha256 = encode(sha256(content), 'hex');
UPDATE matching_businessaccount b SET logo_required = EXISTS (
 SELECT 1 FROM matching_businesslogo l WHERE l.business_id = b.id);
UPDATE matching_companydirectoryentry e SET logo_required = EXISTS (
 SELECT 1 FROM matching_companydirectorylogo l WHERE l.entry_id = e.id);

CREATE FUNCTION matching_logo_policy_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (TG_OP = 'INSERT' AND NOT NEW.logo_required) OR
    (TG_OP = 'UPDATE' AND OLD.logo_required AND NOT NEW.logo_required) THEN
  RAISE EXCEPTION 'advertiser_logo_legacy_exemption_forbidden' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER business_logo_policy BEFORE INSERT OR UPDATE ON matching_businessaccount
 FOR EACH ROW EXECUTE FUNCTION matching_logo_policy_guard();
CREATE TRIGGER directory_logo_policy BEFORE INSERT OR UPDATE ON matching_companydirectoryentry
 FOR EACH ROW EXECUTE FUNCTION matching_logo_policy_guard();

CREATE FUNCTION matching_logo_bytes_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF octet_length(NEW.content) NOT BETWEEN 1 AND 2097152 OR
    substring(NEW.content FROM 1 FOR 4) <> decode('52494646','hex') OR
    substring(NEW.content FROM 9 FOR 4) <> decode('57454250','hex') OR
    NEW.content_sha256 <> encode(sha256(NEW.content), 'hex') THEN
  RAISE EXCEPTION 'advertiser_logo_invalid_bytes' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER business_logo_bytes BEFORE INSERT OR UPDATE OF content, content_sha256 ON matching_businesslogo
 FOR EACH ROW EXECUTE FUNCTION matching_logo_bytes_guard();
CREATE TRIGGER directory_logo_bytes BEFORE INSERT OR UPDATE OF content, content_sha256 ON matching_companydirectorylogo
 FOR EACH ROW EXECUTE FUNCTION matching_logo_bytes_guard();

CREATE FUNCTION matching_check_business_logo(target bigint) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS (SELECT 1 FROM matching_businessaccount b WHERE b.id=target AND b.logo_required AND
   (b.status <> 'UNVERIFIED' OR b.consented_at IS NOT NULL OR b.waitlist_requested_at IS NOT NULL OR
    b.directory_registered_at IS NOT NULL OR b.started_at IS NOT NULL) AND NOT EXISTS
   (SELECT 1 FROM matching_businesslogo l WHERE l.business_id=b.id AND octet_length(l.content)>0)) THEN
  RAISE EXCEPTION 'advertiser_business_logo_required' USING ERRCODE='23514';
 END IF;
END $$;
CREATE FUNCTION matching_check_directory_logo(target uuid) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS (SELECT 1 FROM matching_companydirectoryentry e WHERE e.id=target AND e.logo_required AND
   e.status='PUBLISHED' AND NOT EXISTS (SELECT 1 FROM matching_companydirectorylogo l
     WHERE l.entry_id=e.id AND octet_length(l.content)>0)) THEN
  RAISE EXCEPTION 'advertiser_directory_logo_required' USING ERRCODE='23514';
 END IF;
END $$;
CREATE FUNCTION matching_logo_completion_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_TABLE_NAME='matching_businessaccount' THEN
  PERFORM matching_check_business_logo(NEW.id);
 ELSIF TG_TABLE_NAME='matching_companydirectoryentry' THEN
  PERFORM matching_check_directory_logo(NEW.id);
 ELSIF TG_TABLE_NAME='matching_businesslogo' THEN
  IF TG_OP<>'INSERT' THEN PERFORM matching_check_business_logo(OLD.business_id); END IF;
  IF TG_OP<>'DELETE' THEN PERFORM matching_check_business_logo(NEW.business_id); END IF;
 ELSE
  IF TG_OP<>'INSERT' THEN PERFORM matching_check_directory_logo(OLD.entry_id); END IF;
  IF TG_OP<>'DELETE' THEN PERFORM matching_check_directory_logo(NEW.entry_id); END IF;
 END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER business_logo_completion AFTER INSERT OR UPDATE ON matching_businessaccount
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION matching_logo_completion_guard();
CREATE CONSTRAINT TRIGGER directory_logo_completion AFTER INSERT OR UPDATE ON matching_companydirectoryentry
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION matching_logo_completion_guard();
CREATE CONSTRAINT TRIGGER business_logo_presence AFTER INSERT OR UPDATE OR DELETE ON matching_businesslogo
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION matching_logo_completion_guard();
CREATE CONSTRAINT TRIGGER directory_logo_presence AFTER INSERT OR UPDATE OR DELETE ON matching_companydirectorylogo
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION matching_logo_completion_guard();

CREATE FUNCTION matching_logo_parent_lock() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_TABLE_NAME='matching_businesslogo' THEN
  IF TG_OP<>'INSERT' THEN
   PERFORM id FROM matching_businessaccount WHERE id=OLD.business_id FOR UPDATE;
  END IF;
  IF TG_OP<>'DELETE' THEN
   UPDATE matching_businessaccount SET logo_required=true WHERE id=NEW.business_id AND NOT logo_required;
   PERFORM id FROM matching_businessaccount WHERE id=NEW.business_id FOR UPDATE;
  END IF;
 ELSE
  IF TG_OP<>'INSERT' THEN
   PERFORM id FROM matching_companydirectoryentry WHERE id=OLD.entry_id FOR UPDATE;
  END IF;
  IF TG_OP<>'DELETE' THEN
   UPDATE matching_companydirectoryentry SET logo_required=true WHERE id=NEW.entry_id AND NOT logo_required;
   PERFORM id FROM matching_companydirectoryentry WHERE id=NEW.entry_id FOR UPDATE;
  END IF;
 END IF;
 RETURN CASE WHEN TG_OP='DELETE' THEN OLD ELSE NEW END;
END $$;
CREATE TRIGGER business_logo_parent BEFORE INSERT OR UPDATE OR DELETE ON matching_businesslogo
 FOR EACH ROW EXECUTE FUNCTION matching_logo_parent_lock();
CREATE TRIGGER directory_logo_parent BEFORE INSERT OR UPDATE OR DELETE ON matching_companydirectorylogo
 FOR EACH ROW EXECUTE FUNCTION matching_logo_parent_lock();
"""


def install(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        raise RuntimeError("Logo completion constraints require PostgreSQL.")
    schema_editor.execute(SQL)


class Migration(migrations.Migration):
    dependencies = [("matching", "0044_logo_candidate_merge")]
    operations = [
        migrations.AddField(model_name="businessaccount", name="logo_required", field=models.BooleanField(default=True, db_default=True, editable=False)),
        migrations.AddField(model_name="companydirectoryentry", name="logo_required", field=models.BooleanField(default=True, db_default=True, editable=False)),
        migrations.AddField(model_name="businesslogo", name="content_sha256", field=models.CharField(max_length=64, default="", db_default="", editable=False)),
        migrations.AddField(model_name="companydirectorylogo", name="content_sha256", field=models.CharField(max_length=64, default="", db_default="", editable=False)),
        # Irreversible: a code rollback must not silently remove logo enforcement.
        migrations.RunPython(install),
    ]
