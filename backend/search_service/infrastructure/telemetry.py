from contextlib import contextmanager
import logging
import threading
from typing import Dict, Iterator, Optional, Sequence, Tuple

from django.conf import settings

LOG = logging.getLogger(__name__)

DEFAULT_LATENCY_BUCKETS: Tuple[float, ...] = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
)


def _format_labels(labels: Tuple[Tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    parts = [
        f'{k}="{str(v).replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}"'
        for k, v in labels
    ]
    return "{" + ",".join(parts) + "}"


class MetricsRegistry:
    """
    Lightweight, thread-safe Prometheus exposition registry (counters & histograms).

    Renders Prometheus text exposition format 0.0.4 at `GET /metrics` with zero
    mandatory third-party dependencies.
    """

    def __init__(self, buckets: Sequence[float] = DEFAULT_LATENCY_BUCKETS):
        self._lock = threading.Lock()
        self._buckets = tuple(sorted(buckets))
        self._counters: Dict[Tuple[str, Tuple[Tuple[str, str], ...]], float] = {}
        self._counter_help: Dict[str, str] = {}
        self._histograms: Dict[
            Tuple[str, Tuple[Tuple[str, str], ...]], Dict[str, object]
        ] = {}
        self._histogram_help: Dict[str, str] = {}

    def inc_counter(
        self,
        name: str,
        amount: float = 1.0,
        labels: Optional[Dict[str, str]] = None,
        help_text: str = "",
    ) -> None:
        label_key = tuple(sorted((labels or {}).items()))
        with self._lock:
            if help_text and name not in self._counter_help:
                self._counter_help[name] = help_text
            key = (name, label_key)
            self._counters[key] = self._counters.get(key, 0.0) + float(amount)

    def observe_histogram(
        self,
        name: str,
        value: float,
        labels: Optional[Dict[str, str]] = None,
        help_text: str = "",
    ) -> None:
        label_key = tuple(sorted((labels or {}).items()))
        with self._lock:
            if help_text and name not in self._histogram_help:
                self._histogram_help[name] = help_text
            key = (name, label_key)
            entry = self._histograms.get(key)
            if entry is None:
                entry = {
                    "buckets": {b: 0 for b in self._buckets},
                    "inf": 0,
                    "sum": 0.0,
                    "count": 0,
                }
                self._histograms[key] = entry
            bucket_map = entry["buckets"]  # type: ignore[assignment]
            for b in self._buckets:
                if value <= b:
                    bucket_map[b] += 1  # type: ignore[index]
            entry["inf"] = int(entry["inf"]) + 1  # type: ignore[arg-type]
            entry["sum"] = float(entry["sum"]) + float(value)  # type: ignore[arg-type]
            entry["count"] = int(entry["count"]) + 1  # type: ignore[arg-type]

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()
            self._histograms.clear()

    def render_prometheus(self) -> str:
        lines = []
        with self._lock:
            counter_names = sorted({name for name, _ in self._counters.keys()})
            for name in counter_names:
                help_text = self._counter_help.get(name, f"{name} counter")
                lines.append(f"# HELP {name} {help_text}")
                lines.append(f"# TYPE {name} counter")
                for (c_name, labels), val in sorted(self._counters.items()):
                    if c_name != name:
                        continue
                    lines.append(f"{name}{_format_labels(labels)} {val:g}")

            hist_names = sorted({name for name, _ in self._histograms.keys()})
            for name in hist_names:
                help_text = self._histogram_help.get(name, f"{name} histogram")
                lines.append(f"# HELP {name} {help_text}")
                lines.append(f"# TYPE {name} histogram")
                for (h_name, labels), entry in sorted(self._histograms.items()):
                    if h_name != name:
                        continue
                    bucket_map = entry["buckets"]  # type: ignore[assignment]
                    for b in self._buckets:
                        b_labels = labels + (("le", f"{b:g}"),)
                        lines.append(
                            f"{name}_bucket{_format_labels(b_labels)} {bucket_map[b]}"
                        )
                    inf_labels = labels + (("le", "+Inf"),)
                    lines.append(
                        f"{name}_bucket{_format_labels(inf_labels)} {entry['inf']}"
                    )
                    lines.append(
                        f"{name}_sum{_format_labels(labels)} {entry['sum']:.6f}"
                    )
                    lines.append(
                        f"{name}_count{_format_labels(labels)} {entry['count']}"
                    )
        return "\n".join(lines) + ("\n" if lines else "")


METRICS = MetricsRegistry()


def record_pipeline_event(stage: str, status: str = "ok") -> None:
    METRICS.inc_counter(
        "malaika_pipeline_messages_total",
        labels={"stage": stage, "status": status},
        help_text="Total ingestion pipeline messages processed per stage and status.",
    )


def record_dlq_event(stage: str) -> None:
    METRICS.inc_counter(
        "malaika_pipeline_dlq_total",
        labels={"stage": stage},
        help_text="Total messages routed to dead-letter queues per pipeline stage.",
    )


@contextmanager
def trace_span(
    name: str, attributes: Optional[Dict[str, str]] = None
) -> Iterator[None]:
    """
    Optional OpenTelemetry span wrapper.

    Activates when `OTEL_ENABLED=1` and `opentelemetry.trace` is installed;
    otherwise acts as a zero-overhead no-op context manager.
    """
    if not getattr(settings, "OTEL_ENABLED", False):
        yield
        return
    try:  # pragma: no cover - optional dependency
        from opentelemetry import trace  # type: ignore

        tracer = trace.get_tracer(
            getattr(settings, "OTEL_SERVICE_NAME", "malaika-search")
        )
        with tracer.start_as_current_span(name) as span:
            for k, v in (attributes or {}).items():
                span.set_attribute(k, v)
            yield
    except ImportError:
        yield
