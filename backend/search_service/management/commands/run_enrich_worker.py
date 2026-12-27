import json
import logging
import time
from datetime import datetime
from typing import List

from django.conf import settings
from django.core.management.base import BaseCommand

from search_service.ingestion.events import ParsedPage
from search_service.ingestion.workers import EnrichmentWorker

try:  # pragma: no cover - optional dependency
    from kafka import KafkaConsumer
except ImportError:  # pragma: no cover - optional dependency
    KafkaConsumer = None  # type: ignore

LOG = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Consumes parsed pages, enriches them, and emits enriched_doc events."

    def add_arguments(self, parser):
        parser.add_argument("--batch-size", type=int, default=200)
        parser.add_argument("--flush-interval", type=float, default=2.0)

    def handle(self, *args, **options):
        if KafkaConsumer is None:
            raise SystemExit("kafka-python is required to run enrichment worker")

        batch_size = options["batch_size"]
        flush_interval = max(0.1, float(options["flush_interval"]))
        worker = EnrichmentWorker()

        consumer = KafkaConsumer(
            settings.PARSED_PAGE_TOPIC,
            bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
            group_id=f"{settings.KAFKA_CONSUMER_GROUP}-enrich",
            client_id=settings.KAFKA_CLIENT_ID,
            enable_auto_commit=True,
            auto_offset_reset="latest",
            value_deserializer=lambda payload: json.loads(payload.decode("utf-8")),
        )

        LOG.info(
            "Enrichment worker consuming topic=%s batch_size=%s flush_interval=%.1fs",
            settings.PARSED_PAGE_TOPIC,
            batch_size,
            flush_interval,
        )

        batch: List[ParsedPage] = []
        last_flush = time.monotonic()
        try:
            while True:
                records = consumer.poll(timeout_ms=1000, max_records=batch_size)
                for partition_records in records.values():
                    for message in partition_records:
                        payload = message.value
                        batch.append(
                            ParsedPage(
                                url=payload["url"],
                                title=payload.get("title", payload["url"]),
                                text=payload.get("text", ""),
                                markdown=payload.get("markdown", ""),
                                language=payload.get("language", "und"),
                                links=payload.get("links", []),
                                content_hash=payload["content_hash"],
                                fetched_at=datetime.fromisoformat(payload["fetched_at"]),
                                depth=payload.get("depth", 0),
                                canonical_url=payload.get("canonical_url"),
                                domain=payload.get("domain", ""),
                                author=payload.get("author"),
                                published_at=payload.get("published_at"),
                                modified_at=payload.get("modified_at"),
                                source_type=payload.get("source_type", "crawler"),
                            )
                        )
                now = time.monotonic()
                if batch and (
                    len(batch) >= batch_size or (now - last_flush) >= flush_interval
                ):
                    worker.process_batch(batch)
                    batch = []
                    last_flush = now
        except KeyboardInterrupt:
            LOG.info("Enrichment worker shutting down")
        finally:
            if batch:
                worker.process_batch(batch)
            worker.close()
            consumer.close()
