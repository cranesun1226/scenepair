import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

SQL = """
CREATE FUNCTION matching_directory_archive_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE EXCEPTION 'directory_deletion_archive_immutable' USING ERRCODE='23514';
END $$;
CREATE TRIGGER directory_archive_immutable BEFORE UPDATE OR DELETE ON matching_companydirectorydeletion
 FOR EACH ROW EXECUTE FUNCTION matching_directory_archive_immutable();
CREATE FUNCTION matching_deleted_directory_id_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS(SELECT 1 FROM matching_companydirectorydeletion WHERE original_company_id=NEW.id) THEN
  RAISE EXCEPTION 'deleted_directory_id_reserved' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER deleted_directory_id_reserved BEFORE INSERT OR UPDATE OF id ON matching_companydirectoryentry
 FOR EACH ROW EXECUTE FUNCTION matching_deleted_directory_id_guard();
CREATE FUNCTION matching_directory_audit_archive() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE original uuid;
BEGIN
 IF TG_OP='INSERT' THEN
  IF NEW.deleted_directory_id IS NOT NULL AND
   (NEW.directory_entry_id IS NOT NULL OR NEW.offer_id IS NOT NULL OR NEW.business_id IS NOT NULL
    OR NEW.action<>'미가입 무로고 기업 삭제') THEN
   RAISE EXCEPTION 'directory_archive_audit_insert_invalid' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
 END IF;
 IF TG_OP='DELETE' THEN
  IF OLD.deleted_directory_id IS NOT NULL THEN
   RAISE EXCEPTION 'directory_archived_audit_immutable' USING ERRCODE='23514';
  END IF;
  RETURN OLD;
 END IF;
 IF OLD.deleted_directory_id IS NOT NULL AND to_jsonb(NEW) IS DISTINCT FROM to_jsonb(OLD) THEN
  RAISE EXCEPTION 'directory_archived_audit_immutable' USING ERRCODE='23514';
 END IF;
 IF OLD.deleted_directory_id IS NULL AND NEW.deleted_directory_id IS NOT NULL THEN
  SELECT original_company_id INTO original FROM matching_companydirectorydeletion WHERE id=NEW.deleted_directory_id;
  IF OLD.directory_entry_id IS NULL OR OLD.directory_entry_id IS DISTINCT FROM original
   OR NEW.directory_entry_id IS NOT NULL
   OR (to_jsonb(NEW)-'directory_entry_id'-'deleted_directory_id') IS DISTINCT FROM
      (to_jsonb(OLD)-'directory_entry_id'-'deleted_directory_id') THEN
   RAISE EXCEPTION 'directory_audit_archive_handoff_invalid' USING ERRCODE='23514';
  END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER directory_audit_archive BEFORE INSERT OR UPDATE OR DELETE ON matching_operationlog
 FOR EACH ROW EXECUTE FUNCTION matching_directory_audit_archive();
"""


class Migration(migrations.Migration):
    # Additive path also usable before the deferred legacy-contract merge.
    dependencies = [
        ("matching", "0046_required_advertiser_logos"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="CompanyDirectoryDeletion",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("original_company_id", models.UUIDField(editable=False, unique=True)),
                ("name", models.CharField(editable=False, max_length=120)),
                ("snapshot", models.JSONField(editable=False)),
                ("digest", models.CharField(editable=False, max_length=64)),
                ("reason", models.TextField(max_length=1000)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
            options={
                "verbose_name": "기업 삭제 기록",
                "verbose_name_plural": "기업 삭제 기록",
                "default_permissions": ("view",),
            },
        ),
        migrations.AddField(
            model_name="operationlog",
            name="deleted_directory",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="operation_logs",
                to="matching.companydirectorydeletion",
            ),
        ),
        # Irreversible archive retention survives a code rollback.
        migrations.RunSQL(SQL),
    ]
