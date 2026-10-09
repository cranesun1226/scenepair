from django.db import migrations, models

POLICY_SQL = r"""
CREATE OR REPLACE FUNCTION matching_logo_policy_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_TABLE_NAME='matching_companydirectoryentry' THEN
  IF TG_OP='UPDATE' AND OLD.origin IS DISTINCT FROM NEW.origin THEN
   RAISE EXCEPTION 'advertiser_profile_origin_immutable' USING ERRCODE='23514';
  END IF;
  IF NEW.origin='YOUTUBE' THEN
   IF NEW.logo_required OR NEW.linked_business_id IS NOT NULL OR NEW.website<>'' OR
      NEW.observed_identity_key IS NULL OR NEW.observed_identity_key !~ '^[0-9a-f]{64}$' THEN
    RAISE EXCEPTION 'advertiser_youtube_identity_invalid' USING ERRCODE='23514';
   END IF;
  ELSIF NEW.origin<>'MANUAL' THEN
   RAISE EXCEPTION 'advertiser_profile_origin_invalid' USING ERRCODE='23514';
  ELSIF (TG_OP='INSERT' AND NOT NEW.logo_required) OR
        (TG_OP='UPDATE' AND OLD.logo_required AND NOT NEW.logo_required) THEN
   RAISE EXCEPTION 'advertiser_logo_legacy_exemption_forbidden' USING ERRCODE='23514';
  END IF;
  NEW.logo_registration_completed := NEW.logo_registration_completed OR NEW.status='PUBLISHED';
 ELSE
  IF (TG_OP='INSERT' AND NOT NEW.logo_required) OR
     (TG_OP='UPDATE' AND OLD.logo_required AND NOT NEW.logo_required) THEN
   RAISE EXCEPTION 'advertiser_logo_legacy_exemption_forbidden' USING ERRCODE='23514';
  END IF;
  NEW.logo_registration_completed := NEW.logo_registration_completed OR
   (NEW.status<>'UNVERIFIED' OR NEW.consented_at IS NOT NULL OR NEW.waitlist_requested_at IS NOT NULL OR NEW.directory_registered_at IS NOT NULL OR NEW.started_at IS NOT NULL);
 END IF;
 IF TG_OP='UPDATE' THEN NEW.logo_registration_completed := NEW.logo_registration_completed OR OLD.logo_registration_completed; END IF;
 RETURN NEW;
END $$;
"""


class Migration(migrations.Migration):
    # Source profiles are additive at transition; legacy physical removal stays deferred.
    dependencies = [("matching", "0048_directory_deletion_archive")]
    operations = [
        migrations.AddField(
            model_name="companydirectoryentry",
            name="origin",
            field=models.CharField(
                choices=[("MANUAL", "기존·운영 등록"), ("YOUTUBE", "YouTube 원문 광고주")],
                db_default="MANUAL",
                default="MANUAL",
                editable=False,
                max_length=12,
            ),
        ),
        migrations.AddField(
            model_name="companydirectoryentry",
            name="observed_identity_key",
            field=models.CharField(editable=False, max_length=64, null=True, unique=True),
        ),
        migrations.AddField(
            model_name="companyadvertisingevidence",
            name="video_id",
            field=models.CharField(
                blank=True, db_default="", default="", db_index=True, editable=False, max_length=11
            ),
        ),
        # Old slots retain MANUAL defaults and the original company/account logo checks.
        # Do not reverse the guard while YouTube profiles exist.
        migrations.RunSQL(POLICY_SQL),
    ]
