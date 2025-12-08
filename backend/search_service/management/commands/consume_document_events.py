import logging
import time

from django.conf import settings
from django.core.management.base import BaseCommand

from search_service.ingestion.consumers import KafkaDocumentEventConsumer
from search_service.infrastructure.repositories import create_or_update_document

LOG = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Consumes document ingestion events from Kafka and persists them to the datastore."

    def handle(self, *args, **options):
        max_attempts = getattr(settings, "KAFKA_CONSUMER_CONNECT_MAX_ATTEMPTS", 12)
        retry_delay = getattr(settings, "KAFKA_CONSUMER_CONNECT_RETRY_DELAY", 5)
        last_error = None
        consumer = None

        for attempt in range(1, max_attempts + 1):
            try:
                consumer = KafkaDocumentEventConsumer(
                    bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
                    topic=settings.KAFKA_DOCUMENT_TOPIC,
                    group_id=settings.KAFKA_CONSUMER_GROUP,
                    client_id=settings.KAFKA_CLIENT_ID,
                    auto_offset_reset="earliest",
                )
                break
            except RuntimeError as exc:
                last_error = exc
                if attempt == max_attempts:
                    break
                LOG.warning(
                    "Kafka unavailable (attempt %s/%s): %s. Retrying in %s seconds.",
                    attempt,
                    max_attempts,
                    exc,
                    retry_delay,
                )
                time.sleep(retry_delay)

        if consumer is None:
            raise SystemExit(
                f"Kafka consumer unavailable: {last_error}"
            ) from last_error

        LOG.info(
            "Starting document event consumer for topic=%s",
            settings.KAFKA_DOCUMENT_TOPIC,
        )

        def _handle_event(event):
            create_or_update_document(
                url=event.url,
                title=event.title,
                content=event.content,
                language=event.language,
            )
            LOG.info(
                "Persisted document event url=%s source=%s", event.url, event.source
            )

        consumer.consume(_handle_event)
