import logging
from typing import Any, Dict

from django.conf import settings
from elasticsearch_dsl import connections

LOG = logging.getLogger(__name__)

# Settings that relax disk thresholds for the single-node dev cluster.
DISK_WATERMARK_SETTINGS: Dict[str, Any] = {
    "cluster.routing.allocation.disk.watermark.low": "100%",
    "cluster.routing.allocation.disk.watermark.high": "100%",
    "cluster.routing.allocation.disk.watermark.flood_stage": "100%",
    "cluster.routing.allocation.disk.threshold_enabled": False,
}


def ensure_disk_watermarks_relaxed() -> None:
    """
    Disable disk-based shard relocation so tiny dev volumes stay healthy.

    The Docker environment surfaces log noise and blocks indexing once the
    default 90% disk watermark is reached. We relax those limits so the single
    Elasticsearch node keeps operating even when the underlying disk is small.
    """
    try:
        es = connections.get_connection()
    except Exception as exc:  # pragma: no cover - depends on ES availability
        LOG.warning("Unable to acquire Elasticsearch connection: %s", exc)
        return

    payload = {"transient": DISK_WATERMARK_SETTINGS}

    try:
        es.cluster.put_settings(body=payload)
    except Exception as exc:  # pragma: no cover - best-effort safeguard
        LOG.warning("Unable to update Elasticsearch disk thresholds: %s", exc)
        return

    # Watermark breaches set indices to read-only; reset blocks so indexing can continue.
    try:
        es.indices.put_settings(
            index=settings.ES_INDEX,
            body={"index.blocks.read_only_allow_delete": None},
        )
    except Exception as exc:  # pragma: no cover - best-effort safeguard
        LOG.warning(
            "Unable to clear read-only block for %s: %s", settings.ES_INDEX, exc
        )
