import fcntl
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
import time
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import MagicMock, patch

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import serialization

import host
import monitor
from access import policies
from recover import recover
from seal import decrypt, digest, encrypt, generate, oaep
from template import template


class EncryptionTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name)
        self.private, self.public = self.root / "private.pem", self.root / "public.pem"
        generate(self.private, self.public)
        self.source, self.sealed = self.root / "source", self.root / "sealed"
        self.source.write_bytes(os.urandom(2 * 1024 * 1024 + 17))
        encrypt(self.source, self.sealed, self.public)

    def test_streaming_round_trip_and_private_modes(self):
        destination = self.root / "recovered"
        decrypt(self.sealed, destination, self.private)
        self.assertEqual(digest(self.source), digest(destination))
        for path in (self.private, self.sealed, destination):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(self.source.read_bytes()[:100], self.sealed.read_bytes())

    def test_tamper_leaves_no_plaintext(self):
        contents = bytearray(self.sealed.read_bytes())
        contents[-100] ^= 1
        self.sealed.write_bytes(contents)
        destination = self.root / "recovered"
        with self.assertRaises(InvalidTag):
            decrypt(self.sealed, destination, self.private)
        self.assertFalse(destination.exists())
        self.assertFalse(Path(str(destination) + ".partial").exists())

    def test_wrong_key_and_existing_output_are_rejected(self):
        other = self.root / "other.pem"
        generate(other, self.root / "other-public.pem")
        destination = self.root / "recovered"
        with self.assertRaises(ValueError):
            decrypt(self.sealed, destination, other)
        destination.write_text("preserve")
        with self.assertRaises(FileExistsError):
            decrypt(self.sealed, destination, self.private)
        self.assertEqual(destination.read_text(), "preserve")

    def test_kms_recovery_uses_correct_asymmetric_algorithm(self):
        sealed = self.root / "kms.sealed"
        key_arn = "arn:aws:kms:ap-northeast-2:123456789012:key/test-key"
        encrypt(self.source, sealed, self.public, key_arn)
        private = serialization.load_pem_private_key(self.private.read_bytes(), password=None)
        kms = MagicMock()
        kms.decrypt.side_effect = lambda **kwargs: {"Plaintext": private.decrypt(kwargs["CiphertextBlob"], oaep())}
        destination = self.root / "kms-recovered"
        with patch("boto3.client", return_value=kms):
            decrypt(sealed, destination, "kms")
        self.assertEqual(digest(self.source), digest(destination))
        self.assertEqual(kms.decrypt.call_args.kwargs["KeyId"], key_arn)
        self.assertEqual(kms.decrypt.call_args.kwargs["EncryptionAlgorithm"], "RSAES_OAEP_SHA_256")

    def bundle(self, malicious=False):
        dump, env = b"database", b"secret environment"
        (self.root / "database.dump").write_bytes(dump)
        (self.root / "production.env").write_bytes(env)
        manifest = {"format": 1, "database_sha256": digest(self.root / "database.dump"),
                    "environment_sha256": digest(self.root / "production.env")}
        (self.root / "manifest.json").write_text(json.dumps(manifest))
        archive = self.root / "archive.tar"
        with tarfile.open(archive, "w") as bundle:
            for name in ("database.dump", "production.env", "manifest.json"):
                if malicious and name == "production.env":
                    item = tarfile.TarInfo(name)
                    item.type = tarfile.SYMTYPE
                    item.linkname = "../../outside"
                    bundle.addfile(item)
                else:
                    bundle.add(self.root / name, arcname=name)
        sealed = self.root / "archive.sealed"
        encrypt(archive, sealed, self.public)
        return sealed

    def test_recovery_checks_contents_and_never_overwrites(self):
        sealed = self.bundle()
        destination = self.root / "recovery"
        recover(sealed, self.private, destination)
        self.assertTrue((destination / "COMPLETE").exists())
        self.assertEqual((destination / "production.env").read_bytes(), b"secret environment")
        with self.assertRaises(FileExistsError):
            recover(sealed, self.private, destination)

    def test_recovery_rejects_archive_links(self):
        sealed = self.bundle(malicious=True)
        destination = self.root / "recovery"
        with self.assertRaises(ValueError):
            recover(sealed, self.private, destination)
        self.assertFalse(destination.exists())
        self.assertFalse((self.root / "outside").exists())


class MemoryS3:
    def __init__(self):
        self.objects = {}
        self.corrupt_download = False

    def upload_file(self, path, bucket, key, ExtraArgs):
        self.objects[key] = Path(path).read_bytes()

    def download_file(self, bucket, key, path):
        Path(path).write_bytes(b"corrupt" if self.corrupt_download else self.objects[key])

    def copy_object(self, **kwargs):
        self.objects[kwargs["Key"]] = self.objects[kwargs["CopySource"]["Key"]]

    def put_object(self, **kwargs):
        self.objects[kwargs["Key"]] = kwargs["Body"]


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        root = Path(self.work.name)
        public = root / "public.pem"
        self.private = root / "private.pem"
        generate(self.private, public)
        env = root / "production.env"
        env.write_text("SECRET=preserve-this-value\n")
        os.chmod(env, 0o600)
        self.config = {"env_file": str(env), "public_key": str(public), "state_dir": str(root / "state"),
                       "project": "porturun-production", "bucket": "test-bucket", "region": "ap-northeast-2"}
        self.client = MemoryS3()
        self.now = 1800000000
        self.addCleanup(patch.stopall)
        patch("host.postgres", return_value="existing-postgres").start()
        patch("host.run", return_value=b"12506803").start()
        patch("host.backup_capacity", return_value=nullcontext()).start()
        self.restore = patch("host.restore_check").start()
        patch("host.dump_database", side_effect=lambda pg, path: path.write_bytes(b"dump data")).start()

    def test_backup_contains_environment_and_remote_verified_dump(self):
        host.validate_config(self.config)
        host.backup(self.config, self.client, self.now)
        status = json.loads(self.client.objects["status/backup.json"])
        self.assertEqual(status["at"], self.now)
        self.assertEqual(status["restored_at"], self.now)
        self.restore.assert_called_once()
        self.assertEqual(len([key for key in self.client.objects if key.startswith("backups/")]), 3)
        encrypted = Path(self.work.name) / "remote.sealed"
        encrypted.write_bytes(self.client.objects[status["key"]])
        recover(encrypted, self.private, Path(self.work.name) / "recovery")
        self.assertEqual((Path(self.work.name) / "recovery/production.env").read_text(), "SECRET=preserve-this-value\n")
        self.assertNotIn(b"preserve-this-value", encrypted.read_bytes())
        self.assertFalse(list(Path(self.config["state_dir"]).glob("backup-*")))

    def test_corrupt_remote_never_advances_success_status(self):
        host.backup(self.config, self.client, self.now)
        prior = self.client.objects["status/backup.json"]
        local_prior = (Path(self.config["state_dir"]) / "backup.json").read_bytes()
        self.client.corrupt_download = True
        with self.assertRaises(RuntimeError):
            host.backup(self.config, self.client, self.now + 3600)
        self.assertEqual(self.client.objects["status/backup.json"], prior)
        self.assertEqual((Path(self.config["state_dir"]) / "backup.json").read_bytes(), local_prior)

    def test_restore_failure_prevents_upload(self):
        self.restore.side_effect = RuntimeError("failed")
        with self.assertRaises(RuntimeError):
            host.backup(self.config, self.client, self.now)
        self.assertEqual(self.client.objects, {})

    def test_restore_runs_daily_not_every_hour(self):
        host.backup(self.config, self.client, self.now)
        host.backup(self.config, self.client, self.now + 3600)
        self.restore.assert_called_once()
        host.backup(self.config, self.client, self.now + 86400)
        self.assertEqual(self.restore.call_count, 2)

    def test_private_environment_required(self):
        os.chmod(self.config["env_file"], 0o644)
        with self.assertRaises(ValueError):
            host.validate_config(self.config)

    def test_deployment_lock_skips_without_touching_database(self):
        with open(self.config["env_file"] + ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with patch("host.postgres") as postgres:
                host.backup(self.config, self.client, self.now)
            postgres.assert_not_called()
        self.assertEqual(self.client.objects, {})


class MonitorTests(unittest.TestCase):
    def healthy(self, now):
        services = dict.fromkeys(("caddy", "postgres", "redis", "django", "next", "gateway",
                                  "youtube-worker", "matching-worker"), True)
        return {"at": now, "services": services, "memory_available_pct": 60, "disk_free_pct": 70,
                "billing_health": {"policy": "billing-health-v1", **dict.fromkeys((
                    "review_wallets", "review_orders", "review_refunds", "old_confirming_orders",
                    "old_pending_refunds", "old_manual_refunds", "overdue_order_checks",
                    "overdue_refund_checks", "old_webhooks"), 0)},
                "admin_security": {"active_staff": 2, "mfa_ready": 2, "emergency_ready": 1, "alerts_configured": True, "failed_alerts": 0, "overdue_alerts": 0},
                "worker_progress": {name: {"completed_at": now, "created_at": now - 3600}
                                    for name in ("youtube-worker", "matching-worker")}}

    def test_missing_and_future_status_is_not_healthy(self):
        self.assertIn("host_heartbeat_stale", monitor.issues({}, {}, [True] * 4, 10000))
        self.assertFalse(monitor.fresh({"at": 11000}, "at", 10000, 900))
        self.assertEqual(monitor.issues(self.healthy(10000), {"at": 10000, "restored_at": 10000}, [True] * 4, 10000), [])

    def test_failures_are_debounced_and_recover_once(self):
        first, notify = monitor.transition({}, ["backup_stale"], 100)
        self.assertFalse(notify)
        second, notify = monitor.transition(first, ["backup_stale"], 400)
        self.assertTrue(notify)
        third, notify = monitor.transition(second, ["backup_stale"], 700)
        self.assertFalse(notify)
        reminded, notify = monitor.transition(third, ["backup_stale"], 44000)
        self.assertTrue(notify)
        recovered, notify = monitor.transition(reminded, [], 44300)
        self.assertTrue(notify)
        _, notify = monitor.transition(recovered, [], 44600)
        self.assertFalse(notify)

    def test_worker_and_resource_problems_are_detected(self):
        host_status = self.healthy(10000)
        host_status["services"]["matching-worker"] = False
        host_status["disk_free_pct"] = 3
        found = monitor.issues(host_status, {"at": 10000, "restored_at": 10000}, [True, False, True, True], 10000)
        self.assertEqual(found, ["container_unhealthy", "disk_low", "public_endpoint_2"])

    def test_other_flapping_issues_do_not_hide_persistent_worker_stall(self):
        first, notify = monitor.transition({}, ["matching_worker_stalled", "public_endpoint_1"], 100)
        self.assertFalse(notify)
        second, notify = monitor.transition(first, ["matching_worker_stalled"], 400)
        self.assertTrue(notify)
        self.assertEqual(second["active"], ["matching_worker_stalled"])
        third, notify = monitor.transition(second, ["matching_worker_stalled", "public_endpoint_1"], 700)
        self.assertFalse(notify)
        self.assertEqual(third["active"], ["matching_worker_stalled"])
        fourth, notify = monitor.transition(third, ["public_endpoint_1"], 1000)
        self.assertTrue(notify)
        self.assertEqual(fourth["active"], ["public_endpoint_1"])

    def test_live_container_with_stalled_or_missing_cycle_is_detected(self):
        for completed in (8199, 0, None, True, 11000, float("nan")):
            status = self.healthy(10000)
            status["worker_progress"]["matching-worker"]["completed_at"] = completed
            with self.subTest(completed=completed):
                self.assertEqual(monitor.issues(status, {"at": 10000, "restored_at": 10000}, [True] * 4, 10000),
                                 ["matching_worker_stalled"])
        status = self.healthy(10000)
        del status["worker_progress"]
        self.assertEqual(monitor.issues(status, {"at": 10000, "restored_at": 10000}, [True] * 4, 10000),
                         ["matching_worker_stalled", "youtube_worker_stalled"])

    def test_first_batch_grace_expires_and_does_not_renew_on_process_restart(self):
        status = self.healthy(10000)
        status["worker_progress"]["youtube-worker"] = {"completed_at": 0, "created_at": 8200}
        backup = {"at": 10000, "restored_at": 10000}
        self.assertEqual(monitor.issues(status, backup, [True] * 4, 10000), [])
        self.assertIn("youtube_worker_stalled", monitor.issues(status, backup, [True] * 4, 10001))
        status["worker_progress"]["youtube-worker"]["completed_at"] = 8199
        status["worker_progress"]["youtube-worker"]["created_at"] = 9999
        self.assertIn("youtube_worker_stalled", monitor.issues(status, backup, [True] * 4, 10000))

    def test_stall_email_uses_existing_topic_and_recovers_after_new_completion(self):
        s3, sns = MagicMock(), MagicMock()
        stalled = self.healthy(10000)
        stalled["worker_progress"]["matching-worker"]["completed_at"] = 8000
        previous = {}
        with patch.dict(os.environ, {"BACKUP_BUCKET": "test", "ALERT_TOPIC": "existing-topic"}), \
                patch("monitor.boto3.client", side_effect=lambda name, **kwargs: s3 if name == "s3" else sns), \
                patch("monitor.probe", return_value=True), patch("monitor.time.time", return_value=10000):
            for status in (stalled, stalled, self.healthy(10000)):
                with patch("monitor.read_json", side_effect=[status, {"at": 10000, "restored_at": 10000}, previous]):
                    monitor.handler({}, None)
                previous = json.loads(s3.put_object.call_args.kwargs["Body"])
        self.assertEqual(sns.publish.call_count, 2)
        messages = [call.kwargs for call in sns.publish.call_args_list]
        self.assertTrue(all(message["TopicArn"] == "existing-topic" for message in messages))
        self.assertEqual(json.loads(messages[0]["Message"])["issues"], ["matching_worker_stalled"])
        self.assertEqual(json.loads(messages[1]["Message"])["issues"], [])

    def test_sns_failure_does_not_mark_notification_delivered(self):
        s3, sns = MagicMock(), MagicMock()
        sns.publish.side_effect = RuntimeError("temporary SNS failure")
        previous = {"pending": ["public_endpoint_1"], "count": 1}
        with patch.dict(os.environ, {"BACKUP_BUCKET": "test", "ALERT_TOPIC": "topic"}), \
                patch("monitor.boto3.client", side_effect=[s3, sns]), \
                patch("monitor.read_json", side_effect=[self.healthy(10000), {"at": 10000, "restored_at": 10000}, previous]), \
                patch("monitor.probe", side_effect=[False, True, True, True]), patch("monitor.time.time", return_value=10000):
            with self.assertRaises(RuntimeError):
                monitor.handler({}, None)
        s3.put_object.assert_not_called()

    def test_probe_verifies_tls_and_uses_known_health_user_agent(self):
        response = MagicMock()
        response.status = 200
        response.read.return_value = b'{"status":"ok"}'
        response.__enter__.return_value = response
        with patch("monitor.urllib.request.urlopen", return_value=response) as open_url:
            self.assertTrue(monitor.probe(monitor.URLS[-1]))
        args, kwargs = open_url.call_args
        self.assertEqual(args[0].get_header("User-agent"), "Porturun-Healthcheck/1.0")
        self.assertEqual(kwargs, {"timeout": 5})


class HostWorkerTests(unittest.TestCase):
    def test_reader_is_bounded_and_failure_does_not_become_success(self):
        item = {"Id": "worker-container", "Created": "2026-09-28T00:00:00.000000Z",
                "State": {"Running": True}}
        with patch("host.run", return_value=b'{"completed_at":1800000000,"extra":"private"}') as run:
            self.assertEqual(host.worker_progress(item), {"completed_at": 1800000000, "created_at": 1790553600})
        self.assertEqual(run.call_args.kwargs["timeout"], 5)
        for response in (b'{}', b'not-json', b'{"completed_at":true}', b'{"completed_at":NaN}'):
            with patch("host.run", return_value=response):
                self.assertEqual(host.worker_progress(item)["completed_at"], 0)
        with patch("host.run", side_effect=subprocess.TimeoutExpired("docker", 5)):
            self.assertEqual(host.worker_progress(item)["completed_at"], 0)


class InfrastructureTests(unittest.TestCase):
    def test_credentials_are_not_embedded_and_backup_user_cannot_delete(self):
        result = template()
        self.assertEqual(result["Resources"]["BackupBucket"]["DeletionPolicy"], "Retain")
        writer = result["Resources"]["BackupWriter"]["Properties"]
        self.assertNotIn("LoginProfile", writer)
        statements = writer["Policies"][0]["PolicyDocument"]["Statement"]
        self.assertNotIn("s3:DeleteObject", json.dumps(statements))
        self.assertNotIn('"Resource": "*"', json.dumps(statements))
        self.assertNotIn("AWS::IAM::AccessKey", json.dumps(result))
        self.assertNotIn("SecretAccessKey", json.dumps(result))
        monitor_role = result["Resources"]["MonitorRole"]["Properties"]
        self.assertNotIn("/backups/", json.dumps(monitor_role))


class OperatorScopeTests(unittest.TestCase):
    def setUp(self):
        self.config = {
            "account": "123456789012", "region": "ap-northeast-2", "username": "porturun-owner",
            "instances": ["arn:aws:lightsail:ap-northeast-2:123456789012:Instance/11111111-2222-3333-4444-555555555555"],
            "bucket": "porturun-recovery-123456789012-ap-northeast-2",
            "key": "arn:aws:kms:ap-northeast-2:123456789012:key/11111111-2222-3333-4444-555555555555",
        }

    def test_foreign_or_wildcard_resources_fail_before_generating_grants(self):
        for changed in (
            {"instances": []}, {"instances": ["*"]},
            {"instances": [self.config["instances"][0].replace("123456789012", "999999999999")]},
            {"instances": [self.config["instances"][0].replace("ap-northeast-2", "us-east-1")]},
            {"instances": [self.config["instances"][0][:-36] + "-" * 36]},
            {"bucket": "another-project-backups"}, {"key": self.config["key"] + "*"},
            {"key": self.config["key"].replace("123456789012", "999999999999")},
        ):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                policies(**{**self.config, **changed})


if __name__ == "__main__":
    unittest.main()


class AdminSecurityMonitorTests(unittest.TestCase):
    healthy = MonitorTests.healthy

    def test_malformed_security_status_is_reported_without_breaking_monitor(self):
        for value in (None, [], "unavailable"):
            state = self.healthy(10000)
            state["admin_security"] = value
            with self.subTest(value=value):
                self.assertIn("admin_security_status_missing", monitor.issues(
                    state, {"at": 10000, "restored_at": 10000}, [True] * 4, 10000))

    def test_no_operators_is_incomplete_setup(self):
        state = self.healthy(10000)
        state["admin_security"].update(active_staff=0, mfa_ready=0, emergency_ready=0)
        result = monitor.issues(state, {"at": 10000, "restored_at": 10000}, [True] * 4, 10000)
        self.assertIn("admin_security_setup_incomplete", result)

    def test_missing_security_status_and_failed_delivery_alert(self):
        state = self.healthy(10000)
        del state["admin_security"]
        self.assertIn("admin_security_status_missing", monitor.issues(state, {"at": 10000, "restored_at": 10000}, [True] * 4, 10000))
        state["admin_security"] = {"active_staff": 2, "mfa_ready": 1, "emergency_ready": 0, "alerts_configured": False, "failed_alerts": 1}
        result = monitor.issues(state, {"at": 10000, "restored_at": 10000}, [True] * 4, 10000)
        self.assertIn("admin_security_setup_incomplete", result)
        self.assertIn("admin_security_alerts_unconfigured", result)
        self.assertIn("admin_security_alert_delivery_failed", result)


class BillingMonitorTests(unittest.TestCase):
    healthy = MonitorTests.healthy

    def test_combined_probe_is_bounded_and_strips_unknown_fields(self):
        item = {"Id": "synthetic-app", "State": {"Running": True}}
        good = self.healthy(10000)
        payload = {"policy": "operations-health-v1", "admin_security": good["admin_security"],
                   "billing_health": {**good["billing_health"], "secret": "never-upload"},
                   "private": "never-upload"}
        with patch("host.run", return_value=json.dumps(payload).encode()) as run:
            result = host.operations_health(item)
        self.assertEqual(result["billing_health"], good["billing_health"])
        self.assertEqual(result["admin_security"], good["admin_security"])
        self.assertEqual(result["status"], "ok")
        self.assertNotIn("never-upload", json.dumps(result))
        self.assertIn("55s", run.call_args.args)
        self.assertEqual(run.call_args.kwargs["timeout"], 65)

    def test_invalid_failed_and_stopped_probes_remain_unknown(self):
        item = {"Id": "synthetic-app", "State": {"Running": True}}
        good = self.healthy(10000)
        for value in (None, [], {}, {"policy": "unknown"}):
            with self.subTest(value=value), patch("host.run", return_value=json.dumps(value).encode()):
                result = host.operations_health(item)
                self.assertEqual(result["billing_health"], {})
                self.assertEqual(result["status"], "invalid")
        payload = {"policy": "operations-health-v1", "admin_security": good["admin_security"],
                   "billing_health": {**good["billing_health"], "review_orders": True}}
        with patch("host.run", return_value=json.dumps(payload).encode()):
            result = host.operations_health(item)
        self.assertEqual(result["admin_security"], good["admin_security"])
        self.assertEqual(result["billing_health"], {})
        for error in (subprocess.TimeoutExpired("synthetic", 65), subprocess.CalledProcessError(124, "synthetic")):
            with patch("host.run", side_effect=error):
                self.assertEqual(host.operations_health(item)["status"], "timeout")
        with patch("host.run") as run:
            self.assertEqual(host.operations_health({"State": {"Running": False}})["status"], "unavailable")
            run.assert_not_called()

    def test_each_financial_problem_has_a_fixed_alert_without_record_details(self):
        expected = {
            "review_wallets": "billing_review_required", "review_orders": "billing_review_required",
            "review_refunds": "billing_review_required",
            "old_confirming_orders": "billing_confirmation_delayed",
            "old_pending_refunds": "billing_refund_delayed",
            "old_manual_refunds": "billing_manual_refund_delayed",
            "overdue_order_checks": "billing_reconciliation_delayed",
            "overdue_refund_checks": "billing_reconciliation_delayed",
            "old_webhooks": "billing_webhook_delayed",
        }
        for key, code in expected.items():
            state = self.healthy(10000)
            state["billing_health"][key] = 1
            with self.subTest(key=key):
                self.assertEqual(monitor.issues(state, {"at": 10000, "restored_at": 10000},
                                               [True] * 4, 10000), [code])

    def test_existing_topic_debounces_financial_alert_and_notifies_recovery(self):
        s3, sns = MagicMock(), MagicMock()
        delayed = self.healthy(10000)
        delayed["billing_health"]["old_pending_refunds"] = 1
        previous = {}
        with patch.dict(os.environ, {"BACKUP_BUCKET": "test", "ALERT_TOPIC": "existing-topic"}), \
                patch("monitor.boto3.client", side_effect=lambda name, **kwargs: s3 if name == "s3" else sns), \
                patch("monitor.probe", return_value=True), patch("monitor.time.time", return_value=10000):
            for state in (delayed, delayed, self.healthy(10000)):
                with patch("monitor.read_json", side_effect=[state, {"at": 10000, "restored_at": 10000}, previous]):
                    monitor.handler({}, None)
                previous = json.loads(s3.put_object.call_args.kwargs["Body"])
        self.assertEqual(sns.publish.call_count, 2)
        messages = [call.kwargs for call in sns.publish.call_args_list]
        self.assertEqual(messages[0]["TopicArn"], "existing-topic")
        self.assertEqual(json.loads(messages[0]["Message"])["issues"], ["billing_refund_delayed"])
        self.assertEqual(json.loads(messages[1]["Message"])["issues"], [])


class BackupCapacityTests(unittest.TestCase):
    def test_collector_cap_is_restored_after_success_failure_and_termination(self):
        for failure in (None, RuntimeError("failed backup"), SystemExit(143)):
            with self.subTest(failure=type(failure).__name__):
                collector = {"Id": "collector", "State": {"Running": True},
                             "Config": {"Labels": {"com.docker.compose.service": "advertiser-collector"}},
                             "HostConfig": {"NanoCpus": 150_000_000}}
                base = [{"Id": "caddy", "Config": {"Labels": {"com.docker.compose.service": "caddy"}}}]
                def command(*args, **kwargs):
                    if "active-slot" in str(args):
                        return b"green"
                    if "inspect" in args:
                        return b'[{"HostConfig": {"NanoCpus": 10000000}}]'
                    return b""
                with patch("host.containers", side_effect=[base, [collector]]), patch("host.run", side_effect=command) as run:
                    try:
                        with host.backup_capacity({"project": "production"}):
                            if failure:
                                raise failure
                    except (RuntimeError, SystemExit):
                        if failure is None:
                            raise
                    updates = [call.args for call in run.call_args_list if "update" in call.args]
                self.assertEqual([args[3] for args in updates], ["0.01", "0.15"])

    def test_dump_has_bounded_cpu_private_credentials_and_cleanup_on_timeout(self):
        item = {"Config": {"Env": ["POSTGRES_PASSWORD=synthetic-private-password"]},
                "Image": "sha256:existing-postgres-image"}
        for timeout in (False, True):
            with self.subTest(timeout=timeout), tempfile.TemporaryDirectory() as directory:
                def copy(process, target):
                    if timeout:
                        raise subprocess.TimeoutExpired("pg_dump", 1800)
                    target.write(b"synthetic custom dump")
                with patch("host.run", return_value=json.dumps([item]).encode()), \
                        patch("host.subprocess.Popen") as popen, \
                        patch("host.copy_dump", side_effect=copy), patch("host.subprocess.run") as cleanup:
                    popen.return_value.poll.return_value = 0
                    destination = Path(directory) / "database.dump"
                    if timeout:
                        with self.assertRaises(subprocess.TimeoutExpired):
                            host.dump_database("postgres-id", destination)
                    else:
                        host.dump_database("postgres-id", destination)
                        self.assertEqual(destination.read_bytes(), b"synthetic custom dump")
                    command = popen.call_args
                    args = command.args[0]
                    self.assertEqual(args[args.index("--cpus") + 1], "0.10")
                    self.assertEqual(args[args.index("--network") + 1], "container:postgres-id")
                    self.assertNotIn("--volume", args)
                    self.assertNotIn("synthetic-private-password", str(args))
                    self.assertEqual(command.kwargs["env"]["PGPASSWORD"], "synthetic-private-password")
                    self.assertIn("--compress=lz4:1", args)
                    self.assertEqual(cleanup.call_args.args[0][1:3], ["rm", "-f"])
                    popen.return_value.stdout.close.assert_called_once()
                    self.assertEqual(destination.stat().st_mode & 0o777, 0o600)


class DumpStreamTests(unittest.TestCase):
    def test_stream_preserves_every_byte_and_limits_consumption_rate(self):
        payload = b"synthetic-dump" * 4096
        process = subprocess.Popen([sys.executable, "-c",
                                    "import sys; sys.stdout.buffer.write(b'synthetic-dump'*4096)"],
                                   stdout=subprocess.PIPE)
        try:
            with tempfile.TemporaryFile() as target:
                started = time.monotonic()
                host.copy_dump(process, target, rate=len(payload) * 2, timeout=5)
                elapsed = time.monotonic() - started
                target.seek(0)
                self.assertEqual(target.read(), payload)
                self.assertGreaterEqual(elapsed, 0.49)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            process.stdout.close()

    def test_silent_and_failed_dump_cannot_report_success(self):
        for script, error in (("import time; time.sleep(10)", subprocess.TimeoutExpired),
                              ("raise SystemExit(2)", subprocess.CalledProcessError)):
            with self.subTest(script=script), tempfile.TemporaryFile() as target:
                process = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE)
                try:
                    with self.assertRaises(error):
                        host.copy_dump(process, target, timeout=0.2)
                finally:
                    if process.poll() is None:
                        process.kill()
                    process.wait()
                    process.stdout.close()


class RestoreReadinessTests(unittest.TestCase):
    def test_socket_only_initialization_cannot_start_restore(self):
        polls, tcp_ready = [], [False]
        def probe(args, **kwargs):
            if "pg_isready" in args:
                polls.append(args)
                # During init a socket is ready, but the final TCP server is not.
                if "-h" not in args:
                    return subprocess.CompletedProcess(args, 0)
                if len(polls) == 1:
                    return subprocess.CompletedProcess(args, 1)
                tcp_ready[0] = True
            return subprocess.CompletedProcess(args, 0)
        def command(*args, **kwargs):
            if args[:2] == ("docker", "run"):
                self.assertEqual(args[args.index("--cpus") + 1], "0.10")
            if "pg_restore" in args:
                self.assertEqual(kwargs["timeout"], 2700)
            if "createuser" in args:
                self.assertTrue(tcp_ready[0], "restore started during temporary initialization")
            return b"1"
        with tempfile.TemporaryDirectory() as directory:
            dump = Path(directory) / "database.dump"
            dump.write_bytes(b"synthetic-dump")
            with patch("host.run", side_effect=command), patch("host.subprocess.run", side_effect=probe), patch("host.time.sleep"):
                host.restore_check(dump)
        self.assertEqual(len(polls), 2)


class CapacityMonitorTests(unittest.TestCase):
    def test_backup_load_with_spare_cpu_does_not_send_overload_or_recovery_email(self):
        s3, sns = MagicMock(), MagicMock()
        previous = {}
        # Actual host samples from the 2026-11-15 overload/recovery incident.
        samples = ((1.34, 74.5, 0.5), (1.08, 60.1, 0.2), (0.89, 62.5, 0.2))
        with patch.dict(os.environ, {"BACKUP_BUCKET": "test", "ALERT_TOPIC": "existing-topic"}), \
                patch("monitor.boto3.client", side_effect=lambda name, **kwargs: s3 if name == "s3" else sns), \
                patch("monitor.probe", return_value=True), patch("monitor.time.time", return_value=10000):
            for load, busy, steal in samples:
                state = MonitorTests().healthy(10000)
                state["cpu"] = {"load_per_cpu": load, "busy_pct": busy, "steal_pct": steal}
                with patch("monitor.read_json", side_effect=[state, {"at": 10000, "restored_at": 10000}, previous]):
                    monitor.handler({}, None)
                previous = json.loads(s3.put_object.call_args.kwargs["Body"])
        sns.publish.assert_not_called()

    def test_sustained_saturation_still_alerts_with_numeric_cpu_context_and_recovers(self):
        s3, sns = MagicMock(), MagicMock()
        previous = {}
        with patch.dict(os.environ, {"BACKUP_BUCKET": "test", "ALERT_TOPIC": "existing-topic"}), \
                patch("monitor.boto3.client", side_effect=lambda name, **kwargs: s3 if name == "s3" else sns), \
                patch("monitor.probe", return_value=True), patch("monitor.time.time", return_value=10000):
            for busy in (90, 90, 60):
                state = MonitorTests().healthy(10000)
                state["cpu"] = {"load_per_cpu": 1.2, "busy_pct": busy, "steal_pct": 0,
                                "private": "must-not-leak"}
                with patch("monitor.read_json", side_effect=[state, {"at": 10000, "restored_at": 10000}, previous]):
                    monitor.handler({}, None)
                previous = json.loads(s3.put_object.call_args.kwargs["Body"])
        self.assertEqual(sns.publish.call_count, 2)
        alarm, recovery = [json.loads(call.kwargs["Message"]) for call in sns.publish.call_args_list]
        self.assertEqual(alarm["issues"], ["cpu_busy", "cpu_overloaded"])
        self.assertEqual(alarm["cpu"], {"load_per_cpu": 1.2, "busy_pct": 90, "steal_pct": 0})
        self.assertEqual(recovery["issues"], [])

    def test_missing_or_invalid_utilization_retains_old_host_overload_detection(self):
        for telemetry in ({}, {"busy_pct": float("nan"), "steal_pct": 0},
                          {"busy_pct": True, "steal_pct": 0}, {"busy_pct": 60}):
            state = MonitorTests().healthy(10000)
            state["cpu"] = {"load_per_cpu": 1.2, **telemetry}
            with self.subTest(telemetry=telemetry):
                self.assertIn("cpu_overloaded", monitor.issues(
                    state, {"at": 10000, "restored_at": 10000}, [True] * 4, 10000))
                self.assertTrue(all(type(value) in (int, float) and value >= 0
                                    for value in monitor.cpu_metrics(state).values()))

    def test_cpu_limit_and_slow_probe_are_reported_with_normal_business_checks(self):
        state = MonitorTests().healthy(10000)
        state.update(cpu={"load_per_cpu": 1.5, "steal_pct": 80, "busy_pct": 20},
                     operations_probe={"status": "ok", "duration_ms": 39000})
        self.assertEqual(monitor.issues(state, {"at": 10000, "restored_at": 10000}, [True] * 4, 10000),
                         ["cpu_capacity_limited", "cpu_overloaded", "operations_health_slow"])

    def test_timeout_does_not_masquerade_as_business_problem_or_leak_data(self):
        state = MonitorTests().healthy(10000)
        state["operations_probe"] = {"status": "timeout", "duration_ms": 65000}
        state["admin_security"] = {}
        result = monitor.issues(state, {"at": 10000, "restored_at": 10000}, [True] * 4, 10000)
        self.assertIn("operations_health_timeout", result)
        self.assertIn("admin_security_status_missing", result)
        self.assertNotIn("billing_review_required", result)

    def test_cpu_samples_skip_bootstrap_and_detect_cpu_steal_without_waiting(self):
        with tempfile.TemporaryDirectory() as directory, patch("host.os.getloadavg", return_value=(8, 6, 4)), patch("host.os.cpu_count", return_value=4), patch("host.time.time", side_effect=[100, 400]), patch("host.Path.read_text", side_effect=["cpu 10 0 10 100 0 0 0 0\n", FileNotFoundError(), "cpu 20 0 20 120 0 0 0 60\n", json.dumps({"at": 100, "total": 120, "idle": 100, "steal": 0})]):
            first = host.cpu_status(directory)
            second = host.cpu_status(directory)
        self.assertNotIn("steal_pct", first)
        self.assertEqual(second["steal_pct"], 60)
        self.assertEqual(second["busy_pct"], 20)
        self.assertEqual(second["load_per_cpu"], 1.5)
