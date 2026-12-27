import json
import logging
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

    def handle(self, *args, **options):
        if KafkaConsumer is None:
            raise SystemExit("kafka-python is required to run enrichment worker")

        batch_size = options["batch_size"]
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
            "Enrichment worker consuming topic=%s batch_size=%s",
            settings.PARSED_PAGE_TOPIC,
            batch_size,
        )

        batch: List[ParsedPage] = []
        try:
            for message in consumer:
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
                if len(batch) >= batch_size:
                    worker.process_batch(batch)
                    batch = []
        finally:
            if batch:
                worker.process_batch(batch)
            worker.close()
            consumer.close()
