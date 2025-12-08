import json
import logging
from datetime import datetime
from typing import List

from django.conf import settings
from django.core.management.base import BaseCommand

from search_service.ingestion.events import RawFetchRequest
from search_service.ingestion.workers import RawFetchWorker

try:  # pragma: no cover - optional dependency
    from kafka import KafkaConsumer
except ImportError:  # pragma: no cover - optional dependency
    KafkaConsumer = None  # type: ignore

LOG = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Consumes raw fetch requests from Kafka, fetches pages, and emits raw HTML events."

    def add_arguments(self, parser):
        parser.add_argument("--batch-size", type=int, default=100)
        parser.add_argument("--concurrency", type=int, default=20)

    def handle(self, *args, **options):
        if KafkaConsumer is None:
            raise SystemExit("kafka-python is required to run fetch worker")

        batch_size = options["batch_size"]
        concurrency = options["concurrency"]
        worker = RawFetchWorker(concurrency=concurrency)

        consumer = KafkaConsumer(
            settings.RAW_FETCH_TOPIC,
            bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
            group_id=f"{settings.KAFKA_CONSUMER_GROUP}-fetch",
            client_id=settings.KAFKA_CLIENT_ID,
            enable_auto_commit=True,
            auto_offset_reset="latest",
            value_deserializer=lambda payload: json.loads(payload.decode("utf-8")),
        )

        LOG.info(
            "Fetch worker consuming topic=%s batch_size=%s concurrency=%s",
            settings.RAW_FETCH_TOPIC,
            batch_size,
            concurrency,
        )
        batch: List[RawFetchRequest] = []

        try:
            for message in consumer:
                payload = message.value
                batch.append(
                    RawFetchRequest(
                        url=payload["url"],
                        depth=payload.get("depth", 0),
                        requested_at=datetime.fromisoformat(
                            payload.get("requested_at") or datetime.utcnow().isoformat()
                        ),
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
