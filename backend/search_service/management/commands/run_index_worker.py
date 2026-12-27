import json
import logging
import time
from datetime import datetime
from typing import List

from django.conf import settings
from django.core.management.base import BaseCommand

from search_service.ingestion.events import EnrichedDocument
from search_service.ingestion.workers import BulkIndexWorker

try:  # pragma: no cover - optional dependency
    from kafka import KafkaConsumer
except ImportError:  # pragma: no cover - optional dependency
    KafkaConsumer = None  # type: ignore

LOG = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Consumes enriched documents and bulk indexes into Elasticsearch."

    def add_arguments(self, parser):
        parser.add_argument("--batch-size", type=int, default=500)
        parser.add_argument("--batch-bytes", type=int, default=5_000_000)
        parser.add_argument("--flush-interval", type=float, default=2.0)

    def handle(self, *args, **options):
        if KafkaConsumer is None:
            raise SystemExit("kafka-python is required to run index worker")

        batch_size = options["batch_size"]
        batch_bytes = options["batch_bytes"]
        flush_interval = max(0.1, float(options["flush_interval"]))
        worker = BulkIndexWorker(batch_bytes=batch_bytes, batch_size=batch_size)

        consumer = KafkaConsumer(
            settings.ENRICHED_DOC_TOPIC,
            bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
            group_id=f"{settings.KAFKA_CONSUMER_GROUP}-index",
            client_id=settings.KAFKA_CLIENT_ID,
            enable_auto_commit=True,
            auto_offset_reset="latest",
            value_deserializer=lambda payload: json.loads(payload.decode("utf-8")),
        )

        LOG.info(
            "Index worker consuming topic=%s batch_size=%s batch_bytes=%s flush_interval=%.1fs",
            settings.ENRICHED_DOC_TOPIC,
            batch_size,
            batch_bytes,
            flush_interval,
        )

        batch: List[EnrichedDocument] = []
        last_flush = time.monotonic()
        try:
            while True:
                records = consumer.poll(timeout_ms=1000, max_records=batch_size)
                for partition_records in records.values():
                    for message in partition_records:
                        payload = message.value
                        batch.append(
                            EnrichedDocument(
                                url=payload["url"],
                                canonical_url=payload.get("canonical_url"),
                                domain=payload.get("domain", ""),
                                title=payload.get("title", payload["url"]),
                                content=payload.get("content", ""),
                                markdown=payload.get("markdown", ""),
                                language=payload.get("language", "und"),
                                author=payload.get("author"),
                                published_at=payload.get("published_at"),
                                modified_at=payload.get("modified_at"),
                                source_type=payload.get("source_type", "crawler"),
                                dedupe_key=payload["dedupe_key"],
                                backlinks=payload.get("backlinks", []),
                                authority_score=payload.get("authority_score", 0.0),
                                embeddings=payload.get("embeddings"),
                                chunks=payload.get("chunks", []),
                                simhash=payload.get("simhash", ""),
                                quality_score=payload.get("quality_score", 1.0),
                                content_hash=payload.get("content_hash", ""),
                                discovered_at=datetime.fromisoformat(
                                    payload["discovered_at"]
                                ),
                                fetched_at=datetime.fromisoformat(payload["fetched_at"]),
                                depth=payload.get("depth", 0),
                            )
                        )
                now = time.monotonic()
                if batch and (
                    len(batch) >= batch_size or (now - last_flush) >= flush_interval
                ):
                    worker.run(batch)
                    batch = []
                    last_flush = now
        except KeyboardInterrupt:
            LOG.info("Index worker shutting down")
        finally:
            if batch:
                worker.run(batch)
            worker.close()
            consumer.close()
