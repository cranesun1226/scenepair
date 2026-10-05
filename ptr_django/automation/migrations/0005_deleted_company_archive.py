import django.db.models.deletion
from django.db import migrations, models

SQL = """
CREATE FUNCTION advertiser_research_archived_company() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE original uuid;
BEGIN
 IF TG_OP='INSERT' THEN
  IF NEW.deleted_company_id IS NOT NULL THEN
   RAISE EXCEPTION 'official_archive_requires_existing_candidate' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
 END IF;
 IF TG_OP='DELETE' THEN
  IF OLD.deleted_company_id IS NOT NULL THEN
   RAISE EXCEPTION 'official_archived_candidate_immutable' USING ERRCODE='23514';
  END IF;
  RETURN OLD;
 END IF;
 IF OLD.deleted_company_id IS NOT NULL AND to_jsonb(NEW) IS DISTINCT FROM to_jsonb(OLD) THEN
  RAISE EXCEPTION 'official_archived_candidate_immutable' USING ERRCODE='23514';
 END IF;
 IF OLD.deleted_company_id IS NULL AND NEW.deleted_company_id IS NOT NULL THEN
  SELECT original_company_id INTO original FROM matching_companydirectorydeletion WHERE id=NEW.deleted_company_id;
  IF OLD.company_id IS NULL OR OLD.company_id IS DISTINCT FROM original
   OR NEW.company_id IS NOT NULL OR NEW.status<>'ARCHIVED'
   OR (to_jsonb(NEW)-'company_id'-'deleted_company_id'-'status') IS DISTINCT FROM
      (to_jsonb(OLD)-'company_id'-'deleted_company_id'-'status') THEN
   RAISE EXCEPTION 'official_company_archive_handoff_invalid' USING ERRCODE='23514';
  END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER official_archived_company BEFORE INSERT OR UPDATE OR DELETE ON advertiser_research_officialsourcecandidate
 FOR EACH ROW EXECUTE FUNCTION advertiser_research_archived_company();
CREATE FUNCTION advertiser_research_archive_final_state() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS(SELECT 1 FROM matching_companydirectoryentry WHERE id=NEW.original_company_id)
 OR NOT EXISTS(SELECT 1 FROM advertiser_research_officialsourcecandidate
  WHERE deleted_company_id=NEW.id AND company_id IS NULL AND status='ARCHIVED'
   AND id=(NEW.snapshot->'candidate'->>'id')::uuid) THEN
  RAISE EXCEPTION 'directory_archive_requires_completed_deletion' USING ERRCODE='23514';
 END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER directory_archive_final_state AFTER INSERT ON matching_companydirectorydeletion
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION advertiser_research_archive_final_state();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("advertiser_research", "0004_officialsourcecandidate_officialsourcereview_and_more"),
        ("matching", "0048_directory_deletion_archive"),
    ]
    operations = [
        migrations.AddField(
            model_name="officialsourcecandidate",
            name="deleted_company",
            field=models.OneToOneField(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="official_candidate",
                to="matching.companydirectorydeletion",
            ),
        ),
        migrations.RunSQL(SQL),
    ]
