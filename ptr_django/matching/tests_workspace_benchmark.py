"""PERFORMANCE_BENCHMARK=1로 격리 PostgreSQL 테스트 DB에서만 실행한다."""

import json
import os
import statistics
import tracemalloc
from pathlib import Path
from time import perf_counter
from unittest import skipUnless
from unittest.mock import patch

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from . import tests_perf
from .models import Message


def execution_plans(queries):
    """출력에는 SQL·바인딩을 넣지 않고 가장 느린 조회의 수치만 남긴다."""
    result = []
    for query in sorted(queries, key=lambda row: float(row["time"]), reverse=True):
        if not query["sql"].lstrip().upper().startswith("SELECT"):
            continue
        with connection.cursor() as cursor:
            cursor.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query["sql"])
            plan = cursor.fetchone()[0][0]
        nodes = []

        def walk(node):
            nodes.append(node)
            for child in node.get("Plans", []):
                walk(child)

        walk(plan["Plan"])
        result.append(
            {
                "execution_ms": plan["Execution Time"],
                "planning_ms": plan["Planning Time"],
                "rows_processed": sum(
                    node.get("Actual Rows", 0) * node.get("Actual Loops", 0) for node in nodes
                ),
                "rows_filtered": sum(
                    node.get("Rows Removed by Filter", 0) * node.get("Actual Loops", 0)
                    for node in nodes
                ),
                "shared_hit_blocks": plan["Plan"].get("Shared Hit Blocks", 0),
                "shared_read_blocks": plan["Plan"].get("Shared Read Blocks", 0),
                "max_subplan_loops": max(node.get("Actual Loops", 0) for node in nodes),
                "jit_ms": plan.get("JIT", {}).get("Timing", {}).get("Total", 0),
            }
        )
        if len(result) == 3:
            break
    return result


@skipUnless(os.environ.get("PERFORMANCE_BENCHMARK") == "1", "별도 대표 데이터 성능 검사")
class WorkspaceBenchmark(tests_perf.ListQueryBudgetTests):
    def test_representative_data(self):
        self.assertEqual(connection.vendor, "postgresql")
        report = []
        target = self.offers[0]
        for threads, messages in [(0, 0), (20, 5000), (20, 50000), (1000, 5000), (1000, 50000)]:
            if threads == 0:
                from .models import MatchOffer

                MatchOffer.objects.filter(pk=target.pk).update(share_consented_at=None)
            else:
                from .models import MatchOffer

                MatchOffer.objects.filter(pk=target.pk).update(
                    share_consented_at=target.share_consented_at
                )
                for index in range(len(self.offers), threads):
                    self.add_offer(index)
                old = target.messages.count()
                if old > messages:
                    remove = list(
                        target.messages.order_by("-pk").values_list("pk", flat=True)[
                            : old - messages
                        ]
                    )
                    Message.objects.filter(pk__in=remove).delete()
                    old = messages
                Message.objects.bulk_create(
                    [
                        Message(
                            offer=target,
                            author=self.cuser,
                            side="creator",
                            text="대표 데이터 메시지",
                        )
                        for _ in range(messages - old)
                    ],
                    batch_size=1000,
                )
            with connection.cursor() as cursor:
                cursor.execute("ANALYZE")
                cursor.execute("SHOW jit")
                self.assertEqual(cursor.fetchone()[0], "off")
            for name, path in [
                ("legacy", "/api/business/offers/"),
                ("workspace", "/api/business/workspace/"),
            ]:
                times = []
                for _ in range(10):
                    started = perf_counter()
                    response = self.business_client.get(path)
                    times.append((perf_counter() - started) * 1000)
                    self.assertEqual(response.status_code, 200, response.content[:100])
                materialized = 0
                original = Message.from_db

                def counted(*args, **kwargs):
                    nonlocal materialized
                    materialized += 1
                    return original(*args, **kwargs)

                tracemalloc.start()
                with (
                    patch.object(Message, "from_db", side_effect=counted),
                    CaptureQueriesContext(connection) as queries,
                ):
                    response = self.business_client.get(path)
                _, peak = tracemalloc.get_traced_memory()
                tracemalloc.stop()
                if name == "workspace":
                    self.assertEqual(materialized, 0)
                    self.assertLess(len(response.content), 60000)
                row = {
                    "endpoint": name,
                    "threads": threads,
                    "messages_in_largest_thread": messages,
                    "p50_ms": round(statistics.median(times), 2),
                    "p95_ms": round(sorted(times)[-1], 2),
                    "sql_queries": len(queries),
                    "message_objects": materialized,
                    "python_peak_bytes": peak,
                    "response_bytes": len(response.content),
                    "execution_plans": execution_plans(queries.captured_queries),
                }
                report.append(row)
                print("PERF " + json.dumps(row))
        path = os.environ.get("PERFORMANCE_REPORT_PATH")
        if path:
            Path(path).write_text(json.dumps(report, indent=2))

    def test_paid_discovery_plans(self):
        from django.http import QueryDict
        from django.test import override_settings

        from creators.models import DiscoveryAudience, DiscoveryMetric

        from .models import CollaborationPrice, CollaborationProfile
        from .paid_discovery import candidate_page

        for index in range(1, 1000):
            self.add_offer(index)
        now = timezone.now()
        CollaborationProfile.objects.update(
            onboarded_at=now, analytics_consent_version="discovery-v2", analytics_consented_at=now
        )
        profiles = list(CollaborationProfile.objects.all())
        CollaborationPrice.objects.bulk_create(
            [
                CollaborationPrice(profile=profile, ppl_type="SHORTS", amount=200000)
                for profile in profiles
            ]
        )
        metrics = DiscoveryMetric.objects.bulk_create(
            [
                DiscoveryMetric(
                    channel_id=profile.channel_id,
                    content_type=content_type,
                    generation=0,
                    view_sum=20000,
                    sample_count=2,
                    collected_at=now,
                    audience_at=now,
                    audience_available=True,
                )
                for profile in profiles
                for content_type in ("VIDEO_ON_DEMAND", "SHORTS")
            ]
        )
        DiscoveryAudience.objects.bulk_create(
            [
                DiscoveryAudience(metric=metric, age_group=age, gender=gender, percentage=25)
                for metric in metrics
                for age in ("age18-24", "age25-34")
                for gender in ("female", "male")
            ],
            batch_size=1000,
        )
        with connection.cursor() as cursor:
            cursor.execute("ANALYZE")
        report = []
        with override_settings(
            ADVERTISER_MONETIZATION_ENABLED=True, ADVERTISER_AUDIENCE_ENABLED=True
        ):
            for filters in (
                "ordering=cpv_asc",
                "ordering=target_cpv_asc&age=age18-24&gender=female",
            ):
                times = []
                for _ in range(10):
                    started = perf_counter()
                    selected, total, _ = candidate_page(self.buser, QueryDict(filters), limit=20)
                    times.append((perf_counter() - started) * 1000)
                    self.assertEqual(total, 1000)
                    self.assertEqual(len(selected), 20)
                with CaptureQueriesContext(connection) as queries:
                    candidate_page(self.buser, QueryDict(filters), limit=20)
                row = {
                    "endpoint": "paid_discovery_target"
                    if "target" in filters
                    else "paid_discovery",
                    "channels": 1000,
                    "prices": 2000,
                    "p50_ms": round(statistics.median(times), 2),
                    "p95_ms": round(max(times), 2),
                    "sql_queries": len(queries),
                    "execution_plans": execution_plans(queries.captured_queries),
                }
                report.append(row)
                print("PERF " + json.dumps(row))
        path = os.environ.get("PERFORMANCE_REPORT_PATH")
        if path:
            Path(path).write_text(json.dumps(report, indent=2))


@skipUnless(os.environ.get("PERFORMANCE_BENCHMARK") == "1", "별도 대표 데이터 성능 검사")
class RequestPathBenchmark(tests_perf.ListQueryBudgetTests):
    def test_current_requests(self):
        from .models import Brief, Submission

        for index in range(1, 1000):
            self.add_offer(index)
        offer = self.offers[0]
        Message.objects.bulk_create(
            [
                Message(offer=offer, author=self.cuser, side="creator", text="대표 메시지")
                for _ in range(50000)
            ],
            batch_size=1000,
        )
        Brief.objects.bulk_create(
            [
                Brief(offer=offer, version=i, created_by_side="business", notes="대표 가이드" * 100)
                for i in range(1, 501)
            ]
        )
        Submission.objects.bulk_create(
            [
                Submission(
                    offer=offer,
                    version=i,
                    kind="DRAFT",
                    note="대표 제출 메모" * 100,
                    status="CHANGES_REQUESTED",
                )
                for i in range(1, 501)
            ]
        )
        with connection.cursor() as cursor:
            cursor.execute("ANALYZE")
        report = []
        for name, path in (
            ("workspace", "/api/business/workspace/"),
            ("counts_only", "/api/business/workspace/?counts_only=1"),
            ("room_full_legacy", f"/api/business/offers/{offer.pk}/room/"),
            ("room_paged", f"/api/business/offers/{offer.pk}/room/?history=paged"),
            (
                "room_incremental",
                f"/api/business/offers/{offer.pk}/room/?include_context=0&after=999999999",
            ),
        ):
            times = []
            for _ in range(10):
                started = perf_counter()
                response = self.business_client.get(path)
                times.append((perf_counter() - started) * 1000)
                self.assertEqual(response.status_code, 200)
            with CaptureQueriesContext(connection) as queries:
                response = self.business_client.get(path)
            row = {
                "endpoint": name,
                "p50_ms": round(statistics.median(times), 2),
                "max_ms": round(max(times), 2),
                "sql_queries": len(queries),
                "response_bytes": len(response.content),
                "timing": response.headers.get("Server-Timing"),
                "execution_plans": execution_plans(queries.captured_queries),
            }
            report.append(row)
            print("PERF " + json.dumps(row))
        path = os.environ.get("PERFORMANCE_REPORT_PATH")
        if path:
            Path(path).write_text(json.dumps(report, indent=2))
