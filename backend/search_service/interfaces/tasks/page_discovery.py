import logging
from typing import Iterable, List, Optional

from celery import shared_task
from django.conf import settings

from search_service.ingestion.entities import CrawlConfig, CrawlProcessedUrl
from search_service.ingestion.frontier import DjangoCrawlFrontier, FrontierConfig
from search_service.ingestion.events import RawFetchRequest
from search_service.ingestion.publishers import KafkaJSONPublisher

LOG = logging.getLogger(__name__)


def _gather_seed_urls(seed_urls: Optional[Iterable[str]]) -> List[str]:
    gathered = list(seed_urls or [])
    default_seeds = settings.CRAWLER_SEED_URLS
    if default_seeds:
        gathered.extend(default_seeds)
    # remove duplicates while preserving order
    seen = set()
    unique = []
    for url in gathered:
        if not url or url in seen:
            continue
        seen.add(url)
        unique.append(url)
    return unique


# Use the public task name referenced by Celery beat so workers & beat agree.
@shared_task(name="search_service.tasks.discover_and_publish_documents")
def discover_and_publish_documents(
    seed_urls: Optional[Iterable[str]] = None,
    max_depth: Optional[int] = None,
    max_pages: Optional[int] = None,
) -> List[str]:
    """
    Celery entry-point that now only schedules URLs to the fetch stage.

    Fetch/parse/index are decoupled into Kafka pipelines; this task simply
    selects URLs from the frontier and emits RawFetchRequest messages.
    """

    gathered_seeds = _gather_seed_urls(seed_urls)
    config = CrawlConfig(
        user_agent=settings.CRAWLER_USER_AGENT,
        max_depth=settings.CRAWLER_MAX_DEPTH if max_depth is None else max_depth,
        max_pages=settings.CRAWLER_MAX_PAGES if max_pages is None else max_pages,
        max_pages_per_domain=getattr(settings, "CRAWLER_MAX_PAGES_PER_DOMAIN", None),
        per_domain_delay=getattr(settings, "CRAWLER_PER_DOMAIN_DELAY", 0.0),
        same_domain_only=settings.CRAWLER_SAME_DOMAIN_ONLY,
        allowed_schemes=tuple(settings.CRAWLER_ALLOWED_SCHEMES),
    )

    publisher = KafkaJSONPublisher(
        bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
        topic=settings.RAW_FETCH_TOPIC,
        dlq_topic=settings.RAW_FETCH_DLQ_TOPIC,
        client_id=settings.KAFKA_CLIENT_ID,
    )
    frontier = DjangoCrawlFrontier(
        config=FrontierConfig(
            same_domain_only=config.same_domain_only,
            max_pages_per_domain=config.max_pages_per_domain,
        )
    )
    frontier.ensure_seed_urls(gathered_seeds)
    batch = frontier.acquire_batch(config.max_pages)
    if not batch:
        LOG.info("No pending URLs available in crawl frontier; skipping run")
        return []

    urls = []
    processed: List[CrawlProcessedUrl] = []
    for entry in batch:
        req = RawFetchRequest(url=entry.url, depth=entry.depth)
        publisher.publish(
            {
                "url": req.url,
                "depth": req.depth,
                "requested_at": req.requested_at.isoformat(),
            }
        )
        urls.append(entry.url)
        processed.append(
            CrawlProcessedUrl(
                url=entry.url,
                depth=entry.depth,
                status="in_progress",
                error_message=None,
            )
        )
    frontier.mark_processed(processed)
    publisher.close()
    LOG.info("Scheduled %s URLs for fetch across %s seeds", len(urls), len(batch))
    return urls
