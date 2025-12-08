import logging

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from search_service.ingestion.entities import CrawlProcessedUrl
from search_service.ingestion.frontier import DjangoCrawlFrontier, FrontierConfig
from search_service.ingestion.events import RawFetchRequest
from search_service.ingestion.publishers import KafkaJSONPublisher
from search_service.infrastructure.repositories import get_recrawl_job

LOG = logging.getLogger(__name__)


class RecrawlService:
    """
    High-level recrawl service using a classmethod Celery task.
    """

    frontier = DjangoCrawlFrontier(
        FrontierConfig(
            same_domain_only=settings.CRAWLER_SAME_DOMAIN_ONLY,
            max_pages_per_domain=getattr(
                settings, "CRAWLER_MAX_PAGES_PER_DOMAIN", None
            ),
        )
    )
    allowed_schemes = tuple(settings.CRAWLER_ALLOWED_SCHEMES)

    @staticmethod
    @shared_task(bind=True, name="recrawl_url_task")
    def recrawl_task(_celery_self, job_id: str, url: str):
        """
        Celery entrypoint -> delegates to RecrawlService().run(job_id, url)
        """
        service = RecrawlService()
        return service.run(job_id, url)

    def run(self, job_id: str, url: str):
        job = self._start_job(job_id)
        try:
            self._publish_recrawl_request(job, url)
            # Mark as queued for SLA tracking; completion will be updated downstream.
            job.status = "in_progress"
            job.started_at = timezone.now()
            job.save(update_fields=["status", "started_at"])
        except Exception as exc:
            LOG.exception("Error enqueueing recrawl url %s", url)
            self._fail_job(job, str(exc))
            raise

    def _start_job(self, job_id: str):
        job = get_recrawl_job(job_id)
        job.status = "in_progress"
        job.started_at = timezone.now()
        job.save(update_fields=["status", "started_at"])
        return job

    def _complete_job(self, job):
        job.status = "completed"
        job.completed_at = timezone.now()
        job.error_message = ""
        job.save(update_fields=["status", "completed_at", "error_message"])

    def _fail_job(self, job, msg: str):
        job.status = "failed"
        job.completed_at = timezone.now()
        job.error_message = msg
        job.save(update_fields=["status", "completed_at", "error_message"])

    def _publish_recrawl_request(self, job, url: str) -> None:
        publisher = KafkaJSONPublisher(
            bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
            topic=settings.RECRAWL_REQUEST_TOPIC,
            dlq_topic=settings.RECRAWL_REQUEST_DLQ_TOPIC,
            client_id=settings.KAFKA_CLIENT_ID,
        )
        publisher.publish(
            {
                "job_id": str(job.id),
                "url": url,
                "priority": job.priority,
                "due_at": (job.due_at or timezone.now()).isoformat(),
                "deadline": (job.deadline or timezone.now()).isoformat(),
            }
        )
        publisher.close()
