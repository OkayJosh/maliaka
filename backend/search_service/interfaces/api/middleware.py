import time

from search_service.infrastructure.telemetry import METRICS, trace_span


class ObservabilityMiddleware:
    """Records Prometheus HTTP request metrics and optional OpenTelemetry spans."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path or "/"
        method = request.method or "GET"
        if path in {"/metrics", "/healthz"}:
            return self.get_response(request)

        start = time.perf_counter()
        status_code = 500
        with trace_span("http.request", {"http.method": method, "http.route": path}):
            try:
                response = self.get_response(request)
                status_code = getattr(response, "status_code", 200)
                return response
            finally:
                elapsed = time.perf_counter() - start
                normalized_route = self._normalize_route(path)
                METRICS.inc_counter(
                    "malaika_http_requests_total",
                    labels={
                        "method": method,
                        "route": normalized_route,
                        "status": str(status_code),
                    },
                    help_text="Total HTTP requests served by Malaika API.",
                )
                METRICS.observe_histogram(
                    "malaika_http_request_duration_seconds",
                    elapsed,
                    labels={"method": method, "route": normalized_route},
                    help_text="HTTP request latency in seconds.",
                )

    @staticmethod
    def _normalize_route(path: str) -> str:
        segments = [seg for seg in path.split("/") if seg]
        normalized = []
        for seg in segments:
            if len(seg) >= 32 and "-" in seg:
                normalized.append(":id")
            else:
                normalized.append(seg)
        return "/" + "/".join(normalized) + ("/" if path.endswith("/") else "")
