"""Add a narrowly reviewed, one-way source-profile signup handoff before contract."""

import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

POLICY_SQL = r"""
CREATE FUNCTION matching_identity_handoff_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE EXCEPTION 'advertiser_identity_handoff_immutable' USING ERRCODE='23514';
END $$;
CREATE TRIGGER identity_handoff_immutable BEFORE UPDATE OR DELETE ON matching_companyidentityhandoffreview
 FOR EACH ROW EXECUTE FUNCTION matching_identity_handoff_immutable();

CREATE FUNCTION matching_identity_handoff_intake() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF length(btrim(NEW.evidence))=0 OR length(NEW.evidence)>2000 OR
    length(btrim(NEW.reason))=0 OR length(NEW.reason)>1000 OR
    length(btrim(NEW.verified_name))=0 OR NEW.source_identity_key !~ '^[0-9a-f]{64}$' OR
    NOT EXISTS (SELECT 1 FROM auth_user u WHERE u.id=NEW.actor_id AND u.is_active AND u.is_staff) OR
    NOT EXISTS (SELECT 1 FROM matching_companydirectoryentry e WHERE e.id=NEW.company_id
      AND e.origin='YOUTUBE' AND e.observed_identity_key=NEW.source_identity_key AND e.linked_business_id IS NULL) OR
    NOT EXISTS (SELECT 1 FROM matching_businessaccount b JOIN auth_user u ON u.id=b.user_id
      JOIN compliance_businessverification p ON p.business_id=b.id
      JOIN matching_businesslogo l ON l.business_id=b.id
      WHERE b.id=NEW.business_id AND b.status='REVIEW_APPROVED' AND u.is_active
        AND b.directory_registered_at IS NOT NULL AND b.website=NEW.verified_website AND b.website<>''
        AND p.verified_at IS NOT NULL AND p.verified_by_id IS NOT NULL AND length(btrim(p.evidence))>0
        AND p.identity_hash=NEW.business_identity_hash AND NEW.business_identity_hash ~ '^[0-9a-f]{64}$'
        AND l.content_sha256=NEW.logo_sha256 AND l.version=NEW.logo_version) THEN
  RAISE EXCEPTION 'advertiser_identity_handoff_review_required' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER identity_handoff_intake BEFORE INSERT ON matching_companyidentityhandoffreview
 FOR EACH ROW EXECUTE FUNCTION matching_identity_handoff_intake();

CREATE OR REPLACE FUNCTION matching_logo_policy_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_TABLE_NAME='matching_companydirectoryentry' THEN
  IF TG_OP='UPDATE' AND OLD.origin IS DISTINCT FROM NEW.origin THEN
   IF OLD.origin<>'YOUTUBE' OR NEW.origin<>'MANUAL' OR NOT NEW.logo_required OR
      NEW.observed_identity_key IS DISTINCT FROM OLD.observed_identity_key OR
      NOT EXISTS (SELECT 1 FROM matching_companyidentityhandoffreview r
       JOIN matching_businessaccount b ON b.id=r.business_id JOIN auth_user u ON u.id=b.user_id
       JOIN auth_user a ON a.id=r.actor_id JOIN matching_businesslogo l ON l.business_id=b.id
       JOIN compliance_businessverification p ON p.business_id=b.id
       WHERE r.company_id=NEW.id AND r.source_identity_key=OLD.observed_identity_key
         AND r.business_id=NEW.linked_business_id AND r.actor_id=NEW.linked_by_id
         AND r.actor_id=NEW.updated_by_id AND r.created_at=NEW.linked_at
         AND r.verified_name=NEW.name AND r.verified_website=NEW.website
         AND b.status='REVIEW_APPROVED' AND b.directory_registered_at IS NOT NULL AND u.is_active
         AND a.is_active AND a.is_staff AND b.website=r.verified_website
         AND p.verified_at IS NOT NULL AND p.verified_by_id IS NOT NULL AND length(btrim(p.evidence))>0
         AND p.identity_hash=r.business_identity_hash AND l.content_sha256=r.logo_sha256 AND l.version=r.logo_version) THEN
    RAISE EXCEPTION 'advertiser_profile_origin_immutable' USING ERRCODE='23514';
   END IF;
  END IF;
  IF TG_OP='UPDATE' AND OLD.observed_identity_key IS DISTINCT FROM NEW.observed_identity_key THEN
   RAISE EXCEPTION 'advertiser_observed_identity_immutable' USING ERRCODE='23514';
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

CREATE FUNCTION matching_identity_handoff_completion() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF OLD.origin='YOUTUBE' AND NEW.origin='MANUAL' AND NOT EXISTS (
   SELECT 1 FROM matching_companyidentityhandoffreview r JOIN matching_companydirectorylogo l ON l.entry_id=r.company_id
    WHERE r.company_id=NEW.id AND l.content_sha256=r.logo_sha256 AND l.version=r.logo_version
 ) THEN
  RAISE EXCEPTION 'advertiser_identity_handoff_logo_required' USING ERRCODE='23514';
 END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER identity_handoff_completion AFTER UPDATE ON matching_companydirectoryentry
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION matching_identity_handoff_completion();

CREATE FUNCTION matching_identity_handoff_review_completion() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM matching_companydirectoryentry e JOIN matching_companydirectorylogo l ON l.entry_id=e.id
  WHERE e.id=NEW.company_id AND e.origin='MANUAL' AND e.observed_identity_key=NEW.source_identity_key
    AND e.linked_business_id=NEW.business_id AND e.linked_by_id=NEW.actor_id
    AND e.website=NEW.verified_website AND e.name=NEW.verified_name AND e.logo_required
    AND l.content_sha256=NEW.logo_sha256 AND l.version=NEW.logo_version) THEN
  RAISE EXCEPTION 'advertiser_identity_handoff_incomplete' USING ERRCODE='23514';
 END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER identity_handoff_review_completion AFTER INSERT ON matching_companyidentityhandoffreview
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION matching_identity_handoff_review_completion();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("matching", "0052_canonical_evidence_video"),
        ("compliance", "0004_immutable_evidence"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="CompanyIdentityHandoffReview",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("source_identity_key", models.CharField(max_length=64)),
                ("verified_name", models.CharField("독립 근거로 확인한 광고주명", max_length=120)),
                ("verified_website", models.URLField("확인한 공식 사이트", max_length=1000)),
                ("business_identity_hash", models.CharField(max_length=64)),
                ("logo_sha256", models.CharField(max_length=64)),
                ("logo_version", models.UUIDField()),
                (
                    "evidence",
                    models.TextField("광고명·가입 사업자 관계의 독립 검증 근거", max_length=2000),
                ),
                ("reason", models.TextField("인계 사유", max_length=1000)),
                (
                    "created_at",
                    models.DateTimeField(default=django.utils.timezone.now, editable=False),
                ),
                (
                    "company",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="identity_handoff",
                        to="matching.companydirectoryentry",
                    ),
                ),
                (
                    "business",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="matching.businessaccount"
                    ),
                ),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
            options={
                "verbose_name": "영상 광고주 가입 인계 검수",
                "verbose_name_plural": "영상 광고주 가입 인계 검수",
                "default_permissions": ("view",),
            },
        ),
        migrations.RunSQL(POLICY_SQL),
    ]
