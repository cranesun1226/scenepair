"""수치만 기록한다. SQL·바인딩·요청 본문은 읽지 않는다."""

from time import perf_counter

import sentry_sdk
from django.db import connection
from django.http import JsonResponse as DjangoJsonResponse


class JsonResponse(DjangoJsonResponse):
    def __init__(self, *args, **kwargs):
        started = perf_counter()
        super().__init__(*args, **kwargs)
        self.serialization_ms = (perf_counter() - started) * 1000


class PerformanceMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path.startswith("/api/") or request.path == "/api/health/":
            return self.get_response(request)
        started = perf_counter()
        db_ms = 0.0
        queries = 0

        def measure(execute, sql, params, many, context):
            nonlocal db_ms, queries
            queries += 1
            at = perf_counter()
            try:
                return execute(sql, params, many, context)
            finally:
                db_ms += (perf_counter() - at) * 1000

        with connection.execute_wrapper(measure):
            response = self.get_response(request)
        elapsed = (perf_counter() - started) * 1000
        serialization = getattr(response, "serialization_ms", 0)
        response["Server-Timing"] = (
            f"app;dur={elapsed:.2f}, db;dur={db_ms:.2f}, serialize;dur={serialization:.2f}"
        )
        if request.resolver_match:
            sentry_sdk.get_current_scope().set_transaction_name(
                request.resolver_match.route, source="route"
            )
        sentry_sdk.set_tag("http.status_code", response.status_code)
        for name, value, unit in (
            ("api.duration", elapsed, "millisecond"),
            ("db.duration", db_ms, "millisecond"),
            ("db.queries", queries, "none"),
            ("json.duration", serialization, "millisecond"),
        ):
            sentry_sdk.set_measurement(name, value, unit)
        if not response.streaming:
            sentry_sdk.set_measurement("http.response.bytes", len(response.content), "byte")
        return response
