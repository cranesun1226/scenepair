"""Run ordinary tests in parallel and schema/concurrency tests separately."""

import multiprocessing
from urllib.parse import urlsplit, urlunsplit

from django.conf import settings
from django.test import TestCase, TransactionTestCase, override_settings
from django.test import runner as django_runner
from django.test.runner import DiscoverRunner, ParallelTestSuite, iter_test_cases


def worker_caches(config, worker_id):
    isolated = {}
    for alias, original in config.items():
        cache = original.copy()
        if cache.get("BACKEND") == "django_redis.cache.RedisCache":
            url = urlsplit(cache["LOCATION"])
            cache["LOCATION"] = urlunsplit(url._replace(path=f"/{worker_id}"))
        isolated[alias] = cache
    return isolated


def init_group_worker(*args):
    django_runner._init_worker(*args)
    # cache.clear() flushes a Redis DB, so a key prefix alone cannot isolate workers.
    # The check project owns a disposable Redis instance with one DB per process.
    override_settings(CACHES=worker_caches(settings.CACHES, django_runner._worker_id)).enable()


class GroupedParallelSuite(ParallelTestSuite):
    init_worker = init_group_worker


class GroupedDiscoverRunner(DiscoverRunner):
    parallel_test_suite = GroupedParallelSuite

    @classmethod
    def add_arguments(cls, parser):
        super().add_arguments(parser)
        parser.add_argument("--group", choices=("all", "regular", "transaction"), default="all")

    def __init__(self, *args, group="all", **kwargs):
        self.group = group
        # Python 3.14 defaults to forkserver, which Django 5.2's worker setup
        # doesn't support. Use its supported spawn setup instead.
        if multiprocessing.get_start_method() == "forkserver":
            multiprocessing.set_start_method("spawn", force=True)
        super().__init__(*args, **kwargs)

    def build_suite(self, test_labels=None, **kwargs):
        parallel = self.parallel
        self.parallel = 1
        suite = super().build_suite(test_labels, **kwargs)
        self.parallel = parallel
        selected = suite
        if self.group != "all":
            selected = self.test_suite()
            for test in iter_test_cases(suite):
                transactional = isinstance(test, TransactionTestCase) and not isinstance(
                    test, TestCase
                )
                if transactional == (self.group == "transaction"):
                    selected.addTest(test)
            self.log(f"Selected {selected.countTestCases()} {self.group} test(s).")
        # Filter before creating the parallel suite and calculating DB clone count.
        if self.parallel > 1:
            from django.test.runner import partition_suite_by_case

            subsuites = partition_suite_by_case(selected)
            self.parallel = min(self.parallel, len(subsuites))
            if self.parallel > 1:
                selected = self.parallel_test_suite(
                    subsuites,
                    self.parallel,
                    self.failfast,
                    self.debug_mode,
                    self.buffer,
                )
        return selected
