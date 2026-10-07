"""Keep every discovered test in exactly one group, including discovery errors."""

import runpy
import unittest
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.test.runner import DiscoverRunner, ParallelTestSuite, iter_test_cases

from config.test_runner import GroupedDiscoverRunner, worker_caches


class RunnerGroupingTests(SimpleTestCase):
    def test_management_entrypoint_is_safe_for_spawn_worker_import(self):
        with patch("django.core.management.execute_from_command_line") as execute:
            runpy.run_path(str(settings.BASE_DIR / "manage.py"), run_name="worker_import")
        execute.assert_not_called()

    def cases(self):
        class Regular(TestCase):
            def runTest(self):
                pass

        class Transactional(TransactionTestCase):
            def runTest(self):
                pass

        return [
            Regular(),
            Transactional(),
            SimpleTestCase(),
            unittest.loader._FailedTest("missing", ImportError("missing")),
        ]

    def build(self, cases, group, parallel=1):
        runner = GroupedDiscoverRunner(group=group, parallel=parallel, verbosity=0)
        with patch.object(DiscoverRunner, "build_suite", return_value=unittest.TestSuite(cases)):
            return runner.build_suite()

    def test_groups_partition_every_test_without_duplicates(self):
        cases = self.cases()
        regular = list(iter_test_cases(self.build(cases, "regular")))
        transaction = list(iter_test_cases(self.build(cases, "transaction")))
        self.assertEqual(regular, [cases[0], cases[2], cases[3]])
        self.assertEqual(transaction, [cases[1]])
        self.assertCountEqual(regular + transaction, cases)

    def test_parallel_filter_keeps_cases_and_limits_database_clones(self):
        cases = self.cases()
        suite = self.build(cases, "regular", parallel=4)
        self.assertIsInstance(suite, ParallelTestSuite)
        self.assertEqual(suite.processes, 3)
        self.assertEqual(list(iter_test_cases(suite)), [cases[0], cases[2], cases[3]])

    def test_empty_group_and_unfiltered_suite(self):
        cases = self.cases()
        self.assertEqual(self.build([cases[0]], "transaction", parallel=4).countTestCases(), 0)
        self.assertEqual(list(iter_test_cases(self.build(cases, "all"))), cases)

    def test_worker_cache_flush_cannot_clear_another_workers_database(self):
        original = {
            "default": {
                "BACKEND": "django_redis.cache.RedisCache",
                "LOCATION": "redis://redis:6379/0",
                "KEY_PREFIX": "porturun",
            }
        }
        first = worker_caches(original, 1)
        second = worker_caches(original, 2)
        self.assertEqual(first["default"]["LOCATION"], "redis://redis:6379/1")
        self.assertEqual(second["default"]["LOCATION"], "redis://redis:6379/2")
        self.assertEqual(original["default"]["LOCATION"], "redis://redis:6379/0")
