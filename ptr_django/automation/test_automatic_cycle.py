"""운영과 같은 HTTP·lease·예약·만료 사이클의 PostgreSQL 검증."""

import json
from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from automation import test_automatic as fixtures
from automation.collection import LEASE_SECONDS
from automation.models import (
    AutomaticEvidence,
    AutomaticObservation,
    AutomaticSchedule,
    CollectionBatch,
    CollectionJob,
    CollectorState,
)
from matching.advertisers import advertiser_data, visible_advertisers
from matching.models import CompanyDirectoryEntry, CompanyDirectoryLogo


@override_settings(
    ADVERTISER_RESEARCH_ENABLED=True,
    ADVERTISER_RESEARCH_TOKEN="synthetic-cycle-token-with-32-characters",
    ADVERTISER_AUTOMATIC_ENABLED=True,
    ADVERTISER_AUTOMATIC_PUBLISH_ENABLED=False,
)
class AutomaticCycleTests(TestCase):
    payload = fixtures.AutomaticTests.payload
    promotion_payload = fixtures.AutomaticTests.promotion_payload

    def setUp(self):
        fixtures.ResearchTests.setUp(self)
        self.job = CollectionJob.objects.create(
            requested_by=self.operator, kind="automatic", options={"version": 2, "min_views": 10000}
        )
        self.caps = {
            "policy_version": 2,
            "automatic_ready": True,
            "advertiser_identity_version": 2,
            "refresh_feed_version": 1,
            "paid_discovery_version": 1,
        }

    def post(self, operation, body):
        with override_settings(ADVERTISER_AUTOMATIC_ACTOR_ID=self.operator.pk):
            return self.client.post(
                "/internal/advertiser-research/v1/" + operation + "/",
                json.dumps(body),
                content_type="application/json",
                HTTP_AUTHORIZATION="Bearer synthetic-cycle-token-with-32-characters",
            )

    def leased(self):
        response = self.post("claim", self.caps)
        self.assertEqual(response.status_code, 200)
        result = response.json()
        return {"job_id": result["id"], "lease_token": result["lease_token"]}, result

    def test_channel_first_worker_cannot_claim_selective_collection(self):
        legacy = {k: v for k, v in self.caps.items() if k != "paid_discovery_version"}
        self.assertEqual(self.post("claim", legacy).status_code, 204)
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, "QUEUED")
        lease, job = self.leased()
        self.assertEqual(job["options"]["paid_discovery_version"], 1)
        self.assertEqual(job["options"]["source_collection_version"], 2)
        self.assertNotIn("channel_discovery_version", job["options"])

    @override_settings(ADVERTISER_AUTOMATIC_PUBLISH_ENABLED=True)
    def test_publication_status_uses_public_visibility_and_preserves_receipts(self):
        lease, job = self.leased()
        self.assertEqual(job["options"]["publication_status_version"], 1)
        payload = self.promotion_payload()
        video_id = payload["result"]["record"]["video_id"]
        self.assertEqual(self.post("automatic-results", {**lease, **payload}).status_code, 200)
        response = self.post(
            "publication-status", {**lease, "video_ids": [video_id, "NOTKNOWN123"]}
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), {"public_video_ids": [video_id]})
        self.assertEqual(CollectionBatch.objects.count(), 1)
        AutomaticEvidence.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(
            self.post("publication-status", {**lease, "video_ids": [video_id]}).json(),
            {"public_video_ids": []},
        )

    def test_publication_status_rejects_bad_lease_and_invalid_identifier_batches(self):
        lease, _ = self.leased()
        for ids in ([], ["invalid"], ["ABCDEFGHIJK"] * 501):
            self.assertEqual(
                self.post("publication-status", {**lease, "video_ids": ids}).status_code, 409
            )
        self.assertEqual(
            self.post(
                "publication-status", {**lease, "lease_token": "bad", "video_ids": ["ABCDEFGHIJK"]}
            ).status_code,
            409,
        )
        self.assertFalse(CollectionBatch.objects.exists())

    def test_old_worker_cannot_claim_or_schedule_new_contract(self):
        response = self.post("claim", {"policy_version": 2, "automatic_ready": True})
        self.assertEqual(response.status_code, 204)
        self.assertFalse(CollectorState.objects.get().automatic_ready)
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, "QUEUED")

    def test_lost_response_replay_then_next_cycle_accumulates_without_publication(self):
        lease, job = self.leased()
        self.assertEqual(job["options"]["advertiser_identity_version"], 2)
        body = {**lease, **self.promotion_payload()}
        first = self.post("automatic-results", body)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(self.post("automatic-results", body).json(), first.json())
        self.assertEqual(CollectionBatch.objects.count(), 1)
        self.assertEqual(AutomaticEvidence.objects.count(), 1)
        self.assertEqual(
            self.post("finish", {**lease, "status": "COMPLETE", "reason": ""}).status_code, 200
        )
        AutomaticSchedule.objects.update(next_run_at=timezone.now() - timedelta(seconds=1))
        lease2, _ = self.leased()
        body2 = self.promotion_payload()
        body2["result"]["record"].update(
            video_id="LMNOPQRSTUV", url="https://www.youtube.com/watch?v=LMNOPQRSTUV"
        )
        self.assertEqual(self.post("automatic-results", {**lease2, **body2}).status_code, 200)
        company = CompanyDirectoryEntry.objects.get(name="브랜드A")
        self.assertEqual(company.status, "DRAFT")
        self.assertEqual(company.evidence.count(), 2)
        self.assertEqual(CompanyDirectoryLogo.objects.filter(entry=company).count(), 0)
        self.assertEqual(AutomaticEvidence.objects.filter(active=True).count(), 2)
        self.assertFalse(visible_advertisers().filter(pk=company.pk).exists())

    @override_settings(ADVERTISER_AUTOMATIC_PUBLISH_ENABLED=True)
    def test_verified_promotion_http_cycle_publishes_and_replays_without_duplication(self):
        lease, _ = self.leased()
        body = {**lease, **self.promotion_payload()}
        first = self.post("automatic-results", body)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["completed"], 1)
        self.assertEqual(self.post("automatic-results", body).json(), first.json())
        company = visible_advertisers().get(name="브랜드A")
        self.assertEqual(company.status, "PUBLISHED")
        self.assertEqual(CompanyDirectoryLogo.objects.filter(entry=company).count(), 0)
        self.assertTrue(AutomaticEvidence.objects.get().active)
        self.assertEqual(len(advertiser_data(company)["evidence"]), 1)
        self.assertEqual(CollectionBatch.objects.count(), 1)
        self.assertEqual(AutomaticObservation.objects.get().state, "VERIFIED")

    def test_expired_lease_reclaim_rejects_old_worker_and_preserves_receipt(self):
        lease, _ = self.leased()
        body = self.promotion_payload()
        self.assertEqual(self.post("automatic-results", {**lease, **body}).status_code, 200)
        CollectionJob.objects.filter(pk=lease["job_id"]).update(
            lease_until=timezone.now() - timedelta(seconds=LEASE_SECONDS)
        )
        new, _ = self.leased()
        self.assertNotEqual(lease["lease_token"], new["lease_token"])
        self.assertEqual(self.post("automatic-results", {**lease, **body}).status_code, 409)
        self.assertEqual(self.post("automatic-results", {**new, **body}).status_code, 200)
        self.assertEqual(CollectionBatch.objects.count(), 1)

    def test_expired_source_ids_recover_without_returning_original_text(self):
        lease, _ = self.leased()
        body = self.promotion_payload()
        self.assertEqual(self.post("automatic-results", {**lease, **body}).status_code, 200)
        AutomaticObservation.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        call_command("expire_advertiser_research")
        self.assertEqual(AutomaticObservation.objects.get().payload, {})
        response = self.post("refresh-videos", lease)
        self.assertEqual(response.json(), {"video_ids": ["ABCDEFGHIJK"], "next_cursor": ""})
        self.assertEqual(self.post("refresh-videos", {**lease, "cursor": "bad"}).status_code, 409)

    def test_selective_refresh_excludes_old_and_rejected_but_recovers_expiring_ads(self):
        lease, _ = self.leased()
        for video_id, age in (("RECENT00001", 2), ("OLDVIDEO001", 90)):
            body = self.payload(video_id)
            body["result"]["record"]["published_on"] = (
                timezone.localdate() - timedelta(days=age)
            ).isoformat()
            self.assertEqual(self.post("automatic-results", {**lease, **body}).status_code, 200)
        rejected = self.payload("NOTPAID0001")
        rejected["result"]["record"]["paid_promotion"] = False
        rejected["result"]["advertisers"] = []
        self.assertEqual(self.post("automatic-results", {**lease, **rejected}).status_code, 200)

        def selected():
            response = self.post("refresh-videos", {**lease, "selection_version": 2})
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(response.json()["selection_version"], 2)
            return response.json()["video_ids"]

        self.assertEqual(selected(), ["RECENT00001"])
        old = AutomaticEvidence.objects.filter(candidate__video_id="OLDVIDEO001")
        old.update(expires_at=timezone.now() + timedelta(days=2))
        self.assertEqual(set(selected()), {"RECENT00001", "OLDVIDEO001"})
        old.update(expires_at=timezone.now() - timedelta(days=1), active=False)
        self.assertIn("OLDVIDEO001", selected())
        old.update(expires_at=timezone.now() - timedelta(days=8))
        self.assertNotIn("OLDVIDEO001", selected())
        self.assertEqual(CollectionBatch.objects.count(), 3)

    def test_partial_checkpoint_survives_fast_rescheduling(self):
        import uuid

        lease, _ = self.leased()
        run_id = str(uuid.uuid4())
        self.assertEqual(
            self.post(
                "heartbeat", {**lease, **self.caps, "checkpoint": {"run_id": run_id}}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.post(
                "finish", {**lease, "status": "PARTIAL", "reason": "budget_exhausted"}
            ).status_code,
            200,
        )
        next_run = AutomaticSchedule.objects.get().next_run_at
        self.assertGreater(next_run, timezone.now())
        self.assertLess(next_run, timezone.now() + timedelta(minutes=6))
        AutomaticSchedule.objects.update(next_run_at=timezone.now() - timedelta(seconds=1))
        _, new = self.leased()
        self.assertEqual(new["checkpoint"], {"run_id": run_id})

    def test_previous_slot_insert_uses_database_default_for_new_readiness_field(self):
        from django.db import connection

        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO advertiser_research_collectorstate (id, policy_version, extraction_approved, seen_at) VALUES (%s,%s,%s,%s)",
                [1, 2, False, timezone.now()],
            )
        self.assertFalse(CollectorState.objects.get(pk=1).automatic_ready)

    def test_activation_check_ignores_disabled_feature_configuration(self):
        import io

        output = io.StringIO()
        with override_settings(ADVERTISER_AUTOMATIC_ENABLED=False):
            call_command("automatic_collection_check", stdout=output)
        self.assertEqual(output.getvalue().strip(), "automatic-disabled")

    def test_activation_check_requires_keys_actor_and_llm_source_processing(self):
        import io
        import os
        from unittest.mock import patch

        from django.core.management.base import CommandError

        with (
            override_settings(ADVERTISER_AUTOMATIC_ACTOR_ID=self.operator.pk),
            patch.dict(os.environ, {"YOUTUBE_API_KEY": "", "RESEARCH_OPENAI_API_KEY": ""}),
        ):
            with self.assertRaises(CommandError):
                call_command("automatic_collection_check")
        output = io.StringIO()
        env = {
            "YOUTUBE_API_KEY": "synthetic-key",
            "RESEARCH_OPENAI_API_KEY": "synthetic-key",
            "RESEARCH_LLM_DAILY_CALLS": "obsolete",
            "RESEARCH_LLM_DAILY_SEARCH_CALLS": "obsolete",
            "RESEARCH_TRANSCRIPT_DAILY_CALLS": "0",
            "RESEARCH_LLM_APPROVED": "true",
        }
        with (
            override_settings(ADVERTISER_AUTOMATIC_ACTOR_ID=self.operator.pk),
            patch.dict(os.environ, env),
        ):
            call_command("automatic_collection_check", stdout=output)
        self.assertEqual(output.getvalue().strip(), "automatic-collector-v3")
        with (
            override_settings(ADVERTISER_AUTOMATIC_ACTOR_ID=self.operator.pk),
            patch.dict(os.environ, {**env, "RESEARCH_LLM_APPROVED": "false"}),
        ):
            with self.assertRaises(CommandError):
                call_command("automatic_collection_check")

    def test_other_worker_readiness_cannot_authorize_old_worker_request(self):
        from unittest.mock import patch

        self.assertEqual(self.post("ready", self.caps).status_code, 200)
        with patch("automation.collection.report_capabilities"):
            response = self.post("claim", {"policy_version": 2, "automatic_ready": True})
        self.assertEqual(response.status_code, 204)
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, "QUEUED")

    def test_new_usage_counts_and_provider_failure_preserve_pending_checkpoint(self):
        lease, _ = self.leased()
        stats = {
            "discovered": 2000,
            "analysis_pending": 1000,
            "llm_input_tokens": 2000000,
            "llm_output_tokens": 2000,
            "web_search_calls": 30,
            "llm_failed_calls": 1,
            "transcript_calls": 50,
        }
        response = self.post(
            "heartbeat",
            {
                **lease,
                **self.caps,
                "stats": stats,
                "checkpoint": {"run_id": "00000000-0000-0000-0000-000000000001"},
            },
        )
        self.assertEqual(response.status_code, 200)
        response = self.post(
            "finish", {**lease, "status": "PARTIAL", "reason": "llm_rate_limited", "stats": stats}
        )
        self.assertEqual(response.status_code, 200)
        self.job.refresh_from_db()
        self.assertEqual(self.job.checkpoint, {"run_id": "00000000-0000-0000-0000-000000000001"})
        self.assertEqual(self.job.stats, stats)
        self.assertLess(
            AutomaticSchedule.objects.get().next_run_at, timezone.now() + timedelta(minutes=6)
        )

    def test_complete_cycle_checks_new_videos_in_one_hour(self):
        lease, _ = self.leased()
        self.assertEqual(
            self.post("finish", {**lease, "status": "COMPLETE", "reason": ""}).status_code, 200
        )
        next_run = AutomaticSchedule.objects.get().next_run_at
        self.assertGreater(next_run, timezone.now() + timedelta(minutes=59))
        self.assertLess(next_run, timezone.now() + timedelta(minutes=61))

    def test_shutdown_requeues_same_checkpoint_and_options_with_fresh_lease(self):
        from matching.models import OperationLog

        lease, _ = self.leased()
        checkpoint = {"run_id": "00000000-0000-0000-0000-000000000001"}
        CollectionJob.objects.filter(pk=self.job.pk).update(
            options={**self.job.options, "analysis_paused": True, "analysis_control_id": "retained"}
        )
        self.assertEqual(
            self.post(
                "heartbeat",
                {**lease, **self.caps, "checkpoint": checkpoint, "stats": {"videos": 12}},
            ).status_code,
            200,
        )
        body = {**lease, "status": "PARTIAL", "reason": "network_error", "interrupted": True}
        self.assertEqual(self.post("finish", body).json()["status"], "QUEUED")
        self.job.refresh_from_db()
        self.assertEqual(self.job.checkpoint, checkpoint)
        self.assertEqual(self.job.stats["videos"], 12)
        self.assertTrue(self.job.options["analysis_paused"])
        self.assertEqual(self.job.active_key, 1)
        self.assertIsNone(self.job.lease_token)
        self.assertIsNone(self.job.lease_until)
        self.assertTrue(OperationLog.objects.filter(action="수집 작업 인계").exists())
        self.assertEqual(self.post("finish", body).status_code, 409)
        new_lease, new_job = self.leased()
        self.assertEqual(new_job["id"], lease["job_id"])
        self.assertNotEqual(new_lease["lease_token"], lease["lease_token"])
        self.assertEqual(new_job["checkpoint"], checkpoint)
        self.assertEqual(new_job["stats"]["videos"], 12)
        self.assertEqual(new_job["options"]["analysis_control_id"], "retained")
        self.assertEqual(CollectionJob.objects.count(), 1)
        self.assertEqual(self.post("heartbeat", {**lease, **self.caps}).status_code, 409)

    def test_operator_stop_wins_over_shutdown_and_does_not_auto_resume(self):
        from automation.collection import control_job

        lease, _ = self.leased()
        control_job(self.operator, self.job.pk, "stop")
        self.assertEqual(
            self.post(
                "finish",
                {**lease, "status": "PARTIAL", "reason": "network_error", "interrupted": True},
            ).json()["status"],
            "STOPPED",
        )
        self.job.refresh_from_db()
        self.assertEqual(self.job.reason, "operator_stopped")
        AutomaticSchedule.objects.update(next_run_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.post("claim", self.caps).status_code, 204)
        self.assertEqual(CollectionJob.objects.count(), 1)
        control_job(self.operator, self.job.pk, "resume")
        self.assertEqual(self.leased()[1]["id"], str(self.job.pk))

    def test_queued_operator_stop_does_not_auto_resume(self):
        from automation.collection import control_job

        control_job(self.operator, self.job.pk, "stop")
        self.assertEqual(self.post("claim", self.caps).status_code, 204)
        self.job.refresh_from_db()
        self.assertEqual(self.job.reason, "operator_stopped")
        self.assertEqual(CollectionJob.objects.count(), 1)

    def test_shutdown_marker_requires_matching_outcome_and_boolean(self):
        lease, _ = self.leased()
        for changes in [
            {"interrupted": "true"},
            {"interrupted": 1},
            {"status": "COMPLETE"},
            {"reason": "llm_rate_limited"},
        ]:
            with self.subTest(changes=changes):
                self.assertEqual(
                    self.post(
                        "finish",
                        {
                            **lease,
                            "status": "PARTIAL",
                            "reason": "network_error",
                            "interrupted": True,
                            **changes,
                        },
                    ).status_code,
                    409,
                )
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, "RUNNING")
