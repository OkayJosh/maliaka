import logging
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from search_service.ingestion.publishers import KafkaJSONPublisher
from search_service.infrastructure.models import RecrawlJobModel

LOG = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Enqueues pending recrawl jobs that are due onto the recrawl_requests topic."

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit", type=int, default=500, help="Max jobs to enqueue per run"
        )

    def handle(self, *args, **options):
        limit = options["limit"]
        now = timezone.now()
        publisher = KafkaJSONPublisher(
            bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
            topic=settings.RECRAWL_REQUEST_TOPIC,
            dlq_topic=settings.RECRAWL_REQUEST_DLQ_TOPIC,
            client_id=settings.KAFKA_CLIENT_ID,
        )

        queryset = RecrawlJobModel.objects.filter(
            status="pending", due_at__lte=now
        ).order_by("due_at")[:limit]
        count = 0
        for job in queryset:
            payload = {
                "job_id": str(job.id),
                "url": job.url,
                "priority": job.priority,
                "due_at": (job.due_at or now).isoformat(),
                "deadline": (
                    job.deadline
                    or (now + timedelta(seconds=settings.RECRAWL_SLA_SECONDS))
                ).isoformat(),
            }
            publisher.publish(payload)
            job.status = "in_progress"
            job.started_at = now
            job.save(update_fields=["status", "started_at"])
            count += 1
        publisher.close()
        LOG.info("Enqueued %s recrawl jobs due at/before %s", count, now.isoformat())
