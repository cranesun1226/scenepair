import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase

from config import worker_progress
from creators.management.commands.youtube_worker import Command as YoutubeWorker
from matching.management.commands.matching_worker import Command as MatchingWorker


class WorkerProgressTests(SimpleTestCase):
    def test_idle_youtube_cycle_is_progress_and_sleep_is_not_required(self):
        with (
            patch("creators.management.commands.youtube_worker.tick", return_value=False),
            patch("creators.management.commands.youtube_worker.completed_cycle") as completed,
        ):
            YoutubeWorker().handle(once=True)
        completed.assert_called_once_with()

    def test_failed_youtube_cycle_does_not_advance_progress(self):
        with (
            patch("creators.management.commands.youtube_worker.tick", side_effect=RuntimeError),
            patch("creators.management.commands.youtube_worker.completed_cycle") as completed,
        ):
            with self.assertRaises(RuntimeError):
                YoutubeWorker().handle(once=True)
        completed.assert_not_called()

    def test_matching_records_only_after_all_stages_complete(self):
        module = "matching.management.commands.matching_worker."
        stages = [
            "housekeeping",
            "expire_research_records",
            "dispatch_notifications",
            "dispatch_slack_alerts",
            "dispatch_security_alerts",
            "refresh_publications",
            "reconcile",
        ]
        for failed in [None, *stages]:
            with self.subTest(failed=failed), patch(module + "completed_cycle") as completed:
                from contextlib import ExitStack

                with ExitStack() as stack:
                    for name in stages:
                        stack.enter_context(
                            patch(
                                module + name, side_effect=RuntimeError if name == failed else None
                            )
                        )
                    if failed:
                        with self.assertRaises(RuntimeError):
                            MatchingWorker().handle(once=True)
                        completed.assert_not_called()
                    else:
                        MatchingWorker().handle(once=True)
                        completed.assert_called_once_with()

    def test_idle_expiration_is_hourly_and_failed_cleanup_can_retry(self):
        from matching.management.commands.matching_worker import expire_research_records

        module = "matching.management.commands.matching_worker."
        with (
            patch(module + "cache.add", return_value=False),
            patch(module + "call_command") as call,
        ):
            expire_research_records()
            call.assert_not_called()
        with (
            patch(module + "cache.add", return_value=True) as gate,
            patch(module + "call_command") as call,
        ):
            expire_research_records()
            gate.assert_called_once_with("advertiser-research-expiration", True, timeout=3600)
            call.assert_called_once_with("expire_advertiser_research", verbosity=0)
        with (
            patch(module + "cache.add", return_value=True),
            patch(module + "call_command", side_effect=RuntimeError),
            patch(module + "cache.delete") as delete,
        ):
            with self.assertRaises(RuntimeError):
                expire_research_records()
            delete.assert_called_once_with("advertiser-research-expiration")

    def test_atomic_private_completion_is_readable_and_failure_preserves_previous(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "progress.json"
            with (
                patch.object(worker_progress, "PROGRESS_FILE", path),
                patch.object(worker_progress.time, "time", return_value=10000),
            ):
                worker_progress.completed_cycle()
                self.assertEqual(worker_progress.read_progress(), {"completed_at": 10000})
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                with patch.object(worker_progress.os, "replace", side_effect=OSError):
                    with self.assertRaises(OSError):
                        worker_progress.completed_cycle()
                self.assertEqual(worker_progress.read_progress(), {"completed_at": 10000})
                self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_invalid_progress_is_rejected_and_no_extra_fields_are_exported(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "progress.json"
            with patch.object(worker_progress, "PROGRESS_FILE", path):
                for stamp in [True, None, "10000", -1, float("nan"), float("inf")]:
                    path.write_text(json.dumps({"completed_at": stamp}))
                    with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                        worker_progress.read_progress()
                path.write_text(json.dumps({"completed_at": 10000, "extra": "do-not-export"}))
                self.assertEqual(worker_progress.read_progress(), {"completed_at": 10000})
