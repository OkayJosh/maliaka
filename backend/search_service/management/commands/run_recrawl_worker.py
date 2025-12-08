import json
import logging

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from search_service.ingestion.events import RawFetchRequest
from search_service.ingestion.publishers import KafkaJSONPublisher
from search_service.infrastructure.models import RecrawlJobModel

try:  # pragma: no cover - optional dependency
    from kafka import KafkaConsumer
except ImportError:  # pragma: no cover - optional dependency
    KafkaConsumer = None  # type: ignore

LOG = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Consumes recrawl requests and forwards them to the fetch pipeline with priority."

    def add_arguments(self, parser):
        parser.add_argument("--batch-size", type=int, default=200)

    def handle(self, *args, **options):
        if KafkaConsumer is None:
            raise SystemExit("kafka-python is required to run recrawl worker")

        batch_size = options["batch_size"]
        consumer = KafkaConsumer(
            settings.RECRAWL_REQUEST_TOPIC,
            bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
            group_id=f"{settings.KAFKA_CONSUMER_GROUP}-recrawl",
            client_id=settings.KAFKA_CLIENT_ID,
            enable_auto_commit=True,
            auto_offset_reset="latest",
            value_deserializer=lambda payload: json.loads(payload.decode("utf-8")),
        )
        fetch_publisher = KafkaJSONPublisher(
            bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
            topic=settings.RAW_FETCH_TOPIC,
            dlq_topic=settings.RAW_FETCH_DLQ_TOPIC,
            client_id=settings.KAFKA_CLIENT_ID,
        )

        LOG.info(
            "Recrawl worker consuming topic=%s batch_size=%s",
            settings.RECRAWL_REQUEST_TOPIC,
            batch_size,
        )

        batch = []
        try:
            for message in consumer:
                batch.append(message.value)
                if len(batch) >= batch_size:
                    self._process_batch(batch, fetch_publisher)
                    batch = []
        finally:
            if batch:
                self._process_batch(batch, fetch_publisher)
            fetch_publisher.close()
            consumer.close()

    def _process_batch(self, batch, fetch_publisher: KafkaJSONPublisher) -> None:
        now = timezone.now()
        for payload in batch:
            job_id = payload.get("job_id")
            url = payload["url"]
            priority = payload.get("priority", 10)
            due_at = payload.get("due_at")
            deadline = payload.get("deadline")

            fetch_req = RawFetchRequest(url=url, depth=0)
            fetch_publisher.publish(
                {
                    "url": fetch_req.url,
                    "depth": fetch_req.depth,
                    "requested_at": fetch_req.requested_at.isoformat(),
                    "priority": priority,
                    "job_id": job_id,
                    "source": "recrawl",
                }
            )

            if job_id:
                try:
                    job = RecrawlJobModel.objects.get(pk=job_id)
                    job.status = "completed"
                    job.started_at = job.started_at or now
                    job.completed_at = now
                    job.error_message = ""
                    job.save(
                        update_fields=[
                            "status",
                            "started_at",
                            "completed_at",
                            "error_message",
                        ]
                    )
                except RecrawlJobModel.DoesNotExist:
                    LOG.warning("Recrawl job not found job_id=%s url=%s", job_id, url)

            LOG.info(
                "Queued recrawl url=%s job_id=%s due_at=%s deadline=%s",
                url,
                job_id,
                due_at,
                deadline,
            )
