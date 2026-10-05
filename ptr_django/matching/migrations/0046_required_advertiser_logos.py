"""Expand first; preserve exact old missing-logo rows, enforce new completions."""

from django.db import migrations

SQL = r"""
UPDATE matching_businesslogo SET content_sha256 = encode(sha256(content), 'hex');
UPDATE matching_companydirectorylogo SET content_sha256 = encode(sha256(content), 'hex');
UPDATE matching_businessaccount SET logo_registration_completed =
 (status <> 'UNVERIFIED' OR consented_at IS NOT NULL OR waitlist_requested_at IS NOT NULL OR directory_registered_at IS NOT NULL OR started_at IS NOT NULL);
UPDATE matching_companydirectoryentry SET logo_registration_completed = (status='PUBLISHED' OR published_at IS NOT NULL);
UPDATE matching_businessaccount b SET logo_required = NOT (b.logo_registration_completed AND NOT EXISTS (
 SELECT 1 FROM matching_businesslogo l WHERE l.business_id = b.id));
UPDATE matching_companydirectoryentry e SET logo_required = NOT (e.status='PUBLISHED' AND NOT EXISTS (
 SELECT 1 FROM matching_companydirectorylogo l WHERE l.entry_id = e.id));

CREATE FUNCTION matching_logo_policy_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (TG_OP = 'INSERT' AND NOT NEW.logo_required) OR
    (TG_OP = 'UPDATE' AND OLD.logo_required AND NOT NEW.logo_required) THEN
  RAISE EXCEPTION 'advertiser_logo_legacy_exemption_forbidden' USING ERRCODE='23514';
 END IF;
 IF TG_TABLE_NAME='matching_businessaccount' THEN
  NEW.logo_registration_completed := NEW.logo_registration_completed OR
   (NEW.status <> 'UNVERIFIED' OR NEW.consented_at IS NOT NULL OR NEW.waitlist_requested_at IS NOT NULL OR NEW.directory_registered_at IS NOT NULL OR NEW.started_at IS NOT NULL);
 ELSE
  NEW.logo_registration_completed := NEW.logo_registration_completed OR NEW.status='PUBLISHED';
 END IF;
 IF TG_OP='UPDATE' THEN NEW.logo_registration_completed := NEW.logo_registration_completed OR OLD.logo_registration_completed; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER business_logo_policy BEFORE INSERT OR UPDATE ON matching_businessaccount
 FOR EACH ROW EXECUTE FUNCTION matching_logo_policy_guard();
CREATE TRIGGER directory_logo_policy BEFORE INSERT OR UPDATE ON matching_companydirectoryentry
 FOR EACH ROW EXECUTE FUNCTION matching_logo_policy_guard();

CREATE FUNCTION matching_logo_bytes_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog, public AS $$
BEGIN
 IF octet_length(NEW.content) NOT BETWEEN 1 AND 2097152 OR
    substring(NEW.content FROM 1 FOR 4) <> decode('52494646','hex') OR
    substring(NEW.content FROM 9 FOR 4) <> decode('57454250','hex') OR
    NEW.content_sha256 <> encode(sha256(NEW.content), 'hex') THEN
  RAISE EXCEPTION 'advertiser_logo_invalid_bytes' USING ERRCODE='23514';
 END IF;
 IF NEW.validation_seal IS DISTINCT FROM encode(public.hmac(convert_to(TG_TABLE_NAME || '|' ||
   CASE WHEN TG_TABLE_NAME='matching_businesslogo' THEN (to_jsonb(NEW)->>'business_id') ELSE (to_jsonb(NEW)->>'entry_id') END || '|' || NEW.version::text || '|' || NEW.content_sha256, 'UTF8'),
   (SELECT key FROM public.matching_logo_validation_key WHERE singleton), 'sha256'), 'hex') THEN
  RAISE EXCEPTION 'advertiser_logo_decoder_seal_required' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER business_logo_bytes BEFORE INSERT OR UPDATE OF content, content_sha256, validation_seal, version, business_id ON matching_businesslogo
 FOR EACH ROW EXECUTE FUNCTION matching_logo_bytes_guard();
CREATE TRIGGER directory_logo_bytes BEFORE INSERT OR UPDATE OF content, content_sha256, validation_seal, version, entry_id ON matching_companydirectorylogo
 FOR EACH ROW EXECUTE FUNCTION matching_logo_bytes_guard();

CREATE FUNCTION matching_check_business_logo(target bigint) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS (SELECT 1 FROM matching_businessaccount b WHERE b.id=target AND b.logo_required AND
   b.logo_registration_completed AND NOT EXISTS (SELECT 1 FROM auth_user u WHERE u.id=b.user_id AND NOT u.is_active) AND NOT EXISTS
   (SELECT 1 FROM matching_businesslogo l WHERE l.business_id=b.id AND octet_length(l.content)>0)) THEN
  RAISE EXCEPTION 'advertiser_business_logo_required' USING ERRCODE='23514';
 END IF;
END $$;
CREATE FUNCTION matching_check_directory_logo(target uuid) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS (SELECT 1 FROM matching_companydirectoryentry e WHERE e.id=target AND e.logo_required AND
   e.status='PUBLISHED' AND NOT EXISTS (SELECT 1 FROM matching_businessaccount b JOIN auth_user u ON u.id=b.user_id WHERE b.id=e.linked_business_id AND NOT u.is_active) AND NOT EXISTS (SELECT 1 FROM matching_companydirectorylogo l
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
 IF TG_OP='UPDATE' THEN
  IF TG_TABLE_NAME='matching_businesslogo' THEN
   IF OLD.business_id<>NEW.business_id THEN RAISE EXCEPTION 'advertiser_logo_ownership_immutable' USING ERRCODE='23514'; END IF;
  ELSE
   IF OLD.entry_id<>NEW.entry_id THEN RAISE EXCEPTION 'advertiser_logo_ownership_immutable' USING ERRCODE='23514'; END IF;
  END IF;
 END IF;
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
CREATE FUNCTION matching_logo_user_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target bigint; item uuid;
BEGIN
 IF NOT NEW.is_active THEN RETURN NULL; END IF;
 FOR target IN SELECT id FROM matching_businessaccount WHERE user_id=NEW.id LOOP
  PERFORM matching_check_business_logo(target);
  FOR item IN SELECT id FROM matching_companydirectoryentry WHERE linked_business_id=target LOOP
   PERFORM matching_check_directory_logo(item);
  END LOOP;
 END LOOP;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER advertiser_logo_user AFTER UPDATE ON auth_user
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION matching_logo_user_guard();

"""


def install(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        raise RuntimeError("Logo completion constraints require PostgreSQL.")
    from matching.logo_integrity import validate_stored_logo, validation_key, validation_seal

    schema_editor.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
    schema_editor.execute(
        "CREATE TABLE matching_logo_validation_key (singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton), key bytea NOT NULL)"
    )
    schema_editor.execute("REVOKE ALL ON matching_logo_validation_key FROM PUBLIC")
    schema_editor.execute(
        "INSERT INTO matching_logo_validation_key(singleton,key) VALUES (true,%s)",
        [validation_key()],
    )
    # Fully decode, but never rewrite legacy pixels or infer brand/permission review.
    for model_name, parent in [
        ("BusinessLogo", "business_id"),
        ("CompanyDirectoryLogo", "entry_id"),
    ]:
        model = apps.get_model("matching", model_name)
        for logo in model.objects.using(schema_editor.connection.alias).all().iterator():
            digest = validate_stored_logo(logo.content)
            seal = validation_seal(
                model._meta.db_table, getattr(logo, parent), logo.version, digest
            )
            model.objects.using(schema_editor.connection.alias).filter(pk=logo.pk).update(
                content_sha256=digest, validation_seal=seal
            )
    schema_editor.execute(SQL)


class Migration(migrations.Migration):
    dependencies = [
        ("matching", "0043_company_logo_candidates"),
        ("matching", "0045_logo_validation_expansion"),
    ]
    operations = [
        # Irreversible: a code rollback must not silently remove logo enforcement.
        migrations.RunPython(install),
    ]
