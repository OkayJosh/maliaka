from dataclasses import dataclass
from typing import Iterable, List, Sequence

from django.db import transaction
from django.utils import timezone

from search_service.infrastructure.models import CrawlUrlModel
from search_service.ingestion.entities import (
    CrawlProcessedUrl,
    CrawlQueueEntry,
    DiscoveredLink,
)


@dataclass
class FrontierConfig:
    """Configuration for the persistent crawl frontier."""

    same_domain_only: bool = True
    max_pages_per_domain: int | None = None
    fetch_ahead_factor: int = (
        5  # how many more rows to read to improve domain diversity
    )


class DjangoCrawlFrontier:
    """Database-backed crawl frontier that persists URLs between crawler runs."""

    def __init__(self, config: FrontierConfig | None = None):
        self.config = config or FrontierConfig()

    def ensure_seed_urls(self, urls: Iterable[str]) -> None:
        now = timezone.now()
        for url in urls:
            if not url:
                continue
            obj, created = CrawlUrlModel.objects.get_or_create(
                url=url,
                defaults={
                    "depth": 0,
                    "status": "pending",
                    "last_discovered_at": now,
                },
            )
            if created:
                continue

            updates = {"last_discovered_at": now}
            if obj.depth != 0:
                updates["depth"] = 0
            if obj.status != "pending":
                updates["status"] = "pending"
                updates["error_message"] = ""
            if len(updates) == 1:
                continue
            updates["updated_at"] = now
            CrawlUrlModel.objects.filter(id=obj.id).update(**updates)

    def acquire_batch(self, limit: int | None) -> List[CrawlQueueEntry]:
        if not limit or limit <= 0:
            limit = 25
        fetch_limit = limit * max(1, self.config.fetch_ahead_factor)
        with transaction.atomic():
            queryset = (
                CrawlUrlModel.objects.select_for_update(skip_locked=True)
                .filter(status="pending")
                .order_by("last_discovered_at")[:fetch_limit]
            )
            pending_urls = list(queryset)
            selected = self._round_robin_by_domain(pending_urls, limit)
            if selected:
                CrawlUrlModel.objects.filter(
                    id__in=[obj.id for obj in selected]
                ).update(
                    status="in_progress",
                    updated_at=timezone.now(),
                )
        return [CrawlQueueEntry(url=obj.url, depth=obj.depth) for obj in selected]

    def get_cache_metadata(self, urls: Sequence[str]) -> dict[str, dict[str, str]]:
        """Return stored HTTP cache validators and content hashes for a batch of URLs."""
        if not urls:
            return {}
        rows = CrawlUrlModel.objects.filter(url__in=list(urls)).values(
            "url", "etag", "last_modified", "content_hash"
        )
        return {
            row["url"]: {
                "etag": row["etag"] or "",
                "last_modified": row["last_modified"] or "",
                "content_hash": row["content_hash"] or "",
            }
            for row in rows
        }

    def mark_processed(self, processed: Sequence[CrawlProcessedUrl]) -> None:
        now = timezone.now()
        for item in processed:
            status = item.status
            fields = {
                "status": status,
                "updated_at": now,
            }
            if status == "completed":
                fields["last_crawled_at"] = now
                fields["error_message"] = ""
            elif status == "skipped":
                fields["last_crawled_at"] = now
                fields["error_message"] = item.error_message or ""
            elif status == "failed":
                fields["error_message"] = item.error_message or ""
            if item.etag is not None:
                fields["etag"] = item.etag[:255]
            if item.last_modified is not None:
                fields["last_modified"] = item.last_modified[:255]
            if item.content_hash is not None:
                fields["content_hash"] = item.content_hash[:64]
            CrawlUrlModel.objects.filter(url=item.url).update(**fields)

    def enqueue_links(self, links: Sequence[DiscoveredLink]) -> None:
        now = timezone.now()
        for link in links:
            CrawlUrlModel.objects.get_or_create(
                url=link.url,
                defaults={
                    "depth": link.depth,
                    "status": "pending",
                    "last_discovered_at": now,
                },
            )

    def _round_robin_by_domain(
        self, urls: Sequence[CrawlUrlModel], limit: int
    ) -> List[CrawlUrlModel]:
        """Select a domain-diverse batch so a single origin cannot starve others."""
        if not urls:
            return []
        per_domain_budget = self.config.max_pages_per_domain
        buckets: dict[str, List[CrawlUrlModel]] = {}
        for obj in urls:
            domain = self._domain(obj.url)
            buckets.setdefault(domain, []).append(obj)

        ordered_domains = list(buckets.keys())
        selected: List[CrawlUrlModel] = []
        domain_counts: dict[str, int] = {}
        domain_index = 0
        while len(selected) < limit and buckets:
            domain = ordered_domains[domain_index % len(ordered_domains)]
            bucket = buckets.get(domain)
            if not bucket:
                ordered_domains = [d for d in ordered_domains if buckets.get(d)]
                if not ordered_domains:
                    break
                continue

            if (
                per_domain_budget is not None
                and domain_counts.get(domain, 0) >= per_domain_budget
            ):
                buckets[domain] = []
                domain_index += 1
                continue

            selected.append(bucket.pop(0))
            domain_counts[domain] = domain_counts.get(domain, 0) + 1
            domain_index += 1

        return selected

    @staticmethod
    def _domain(url: str) -> str:
        from urllib.parse import urlsplit

        return urlsplit(url).netloc.lower()
