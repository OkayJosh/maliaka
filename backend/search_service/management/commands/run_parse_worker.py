import json
import logging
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

    def handle(self, *args, **options):
        if KafkaConsumer is None:
            raise SystemExit("kafka-python is required to run parse worker")

        batch_size = options["batch_size"]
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
            "Parse worker consuming topic=%s batch_size=%s",
            settings.RAW_FETCHED_TOPIC,
            batch_size,
        )

        batch: List[RawFetchedPage] = []
        try:
            for message in consumer:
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
                if len(batch) >= batch_size:
                    worker.process_batch(batch)
                    batch = []
        finally:
            if batch:
                worker.process_batch(batch)
            worker.close()
            consumer.close()
