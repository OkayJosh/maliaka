import json
import logging
import time
from datetime import datetime
from typing import List

from django.conf import settings
from django.core.management.base import BaseCommand

from search_service.ingestion.events import RawFetchedPage
from search_service.ingestion.workers import ParseWorker

try:  # pragma: no cover - optional dependency
    from kafka import KafkaConsumer
except ImportError:  # pragma: no cover - optional dependency
    KafkaConsumer = None  # type: ignore

LOG = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Consumes raw fetched pages, parses HTML, emits parsed_page events, and updates frontier."

    def add_arguments(self, parser):
        parser.add_argument("--batch-size", type=int, default=200)
        parser.add_argument("--flush-interval", type=float, default=2.0)

    def handle(self, *args, **options):
        if KafkaConsumer is None:
            raise SystemExit("kafka-python is required to run parse worker")

        batch_size = options["batch_size"]
        flush_interval = max(0.1, float(options["flush_interval"]))
        worker = ParseWorker()

        consumer = KafkaConsumer(
            settings.RAW_FETCHED_TOPIC,
            bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
            group_id=f"{settings.KAFKA_CONSUMER_GROUP}-parse",
            client_id=settings.KAFKA_CLIENT_ID,
            enable_auto_commit=True,
            auto_offset_reset="latest",
            value_deserializer=lambda payload: json.loads(payload.decode("utf-8")),
        )

        LOG.info(
            "Parse worker consuming topic=%s batch_size=%s flush_interval=%.1fs",
            settings.RAW_FETCHED_TOPIC,
            batch_size,
            flush_interval,
        )

        batch: List[RawFetchedPage] = []
        last_flush = time.monotonic()
        try:
            while True:
                records = consumer.poll(timeout_ms=1000, max_records=batch_size)
                for partition_records in records.values():
                    for message in partition_records:
                        payload = message.value
                        batch.append(
                            RawFetchedPage(
                                url=payload["url"],
                                blob_key=payload.get("blob_key"),
                                html=payload.get("html"),
                                headers=payload.get("headers", {}),
                                content_type=payload.get("content_type", ""),
                                fetched_at=datetime.fromisoformat(payload["fetched_at"]),
                                content_hash=payload["content_hash"],
                                depth=payload.get("depth", 0),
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
            LOG.info("Parse worker shutting down")
        finally:
            if batch:
                worker.process_batch(batch)
            worker.close()
            consumer.close()
