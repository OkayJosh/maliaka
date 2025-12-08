import asyncio
import json
import logging
import time
import hashlib
import httpx

from datetime import datetime
from typing import Iterable, List, Optional
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup
from django.conf import settings

from search_service.ingestion.blob_store import FileSystemBlobStore
from search_service.ingestion.entities import CrawlProcessedUrl, DiscoveredLink
from search_service.ingestion.events import (
    EnrichedDocument,
    ParsedPage,
    RawFetchRequest,
    RawFetchedPage,
)
from search_service.ingestion.frontier import DjangoCrawlFrontier, FrontierConfig
from search_service.ingestion.publishers import KafkaJSONPublisher

LOG = logging.getLogger(__name__)


def _build_frontier() -> DjangoCrawlFrontier:
    return DjangoCrawlFrontier(
        config=FrontierConfig(
            same_domain_only=settings.CRAWLER_SAME_DOMAIN_ONLY,
            max_pages_per_domain=getattr(
                settings, "CRAWLER_MAX_PAGES_PER_DOMAIN", None
            ),
        )
    )


class RawFetchWorker:
    """Consumes RawFetchRequest messages, fetches pages, and emits RawFetchedPage."""

    def __init__(self, concurrency: int = 20, timeout: float = 10.0):
        self.concurrency = concurrency
        self.timeout = timeout
        self.frontier = _build_frontier()
        self.blob_store = FileSystemBlobStore(settings.RAW_BLOB_STORE_PATH)
        self.producer = KafkaJSONPublisher(
            bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
            topic=settings.RAW_FETCHED_TOPIC,
            dlq_topic=settings.RAW_FETCHED_DLQ_TOPIC,
            client_id=settings.KAFKA_CLIENT_ID,
        )

    async def _fetch(self, client: httpx.AsyncClient, req: RawFetchRequest) -> None:
        start = time.time()
        try:
            resp = await client.get(
                req.url,
                headers={"User-Agent": settings.CRAWLER_USER_AGENT},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            html = resp.text
            content_type = (
                resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
            )
            content_hash, _ = self.blob_store.save_html(html)
            fetched_at = datetime.utcnow()
            fetched = RawFetchedPage(
                url=req.url,
                html=html,
                headers=dict(resp.headers),
                content_type=content_type,
                fetched_at=fetched_at,
                content_hash=content_hash,
                depth=req.depth,
            )
            self._publish_fetched(fetched)
            await self._mark_frontier_async(req.url, req.depth, "completed", None)
            LOG.info(
                "Fetched url=%s hash=%s in %sms",
                req.url,
                content_hash[:8],
                int((time.time() - start) * 1000),
            )
        except Exception as exc:
            LOG.exception("Fetch failure url=%s", req.url)
            await self._mark_frontier_async(req.url, req.depth, "failed", str(exc))
            self._publish_dlq(req, exc)

    def _publish_fetched(self, page: RawFetchedPage) -> None:
        payload = {
            "url": page.url,
            "html": page.html,
            "headers": page.headers,
            "content_type": page.content_type,
            "fetched_at": page.fetched_at.isoformat(),
            "content_hash": page.content_hash,
            "depth": page.depth,
        }
        self.producer.publish(payload)

    def _publish_dlq(self, req: RawFetchRequest, exc: Exception) -> None:
        payload = {
            "url": req.url,
            "depth": req.depth,
            "requested_at": req.requested_at.isoformat(),
            "error": str(exc),
        }
        self.producer.publish_dlq(payload)

    async def _mark_frontier_async(
        self, url: str, depth: int, status: str, error: Optional[str]
    ) -> None:
        await asyncio.to_thread(
            self._mark_frontier_sync,
            url,
            depth,
            status,
            error,
        )

    def _mark_frontier_sync(
        self, url: str, depth: int, status: str, error: Optional[str]
    ) -> None:
        self.frontier.mark_processed(
            [
                CrawlProcessedUrl(
                    url=url,
                    depth=depth,
                    status=status,
                    error_message=error,
                )
            ]
        )

    def process_batch(self, messages: List[RawFetchRequest]) -> None:
        if not messages:
            return

        async def _runner():
            async with httpx.AsyncClient(follow_redirects=True) as client:
                sem = asyncio.Semaphore(self.concurrency)

                async def _bounded_fetch(req: RawFetchRequest):
                    async with sem:
                        await self._fetch(client, req)

                await asyncio.gather(*[_bounded_fetch(msg) for msg in messages])

        asyncio.run(_runner())

    def run(self, messages: Iterable[RawFetchRequest]) -> None:
        self.process_batch(list(messages))
        self.close()

    def close(self) -> None:
        self.producer.close()


class ParseWorker:
    """Consumes RawFetchedPage messages and emits ParsedPage."""

    def __init__(self):
        self.frontier = _build_frontier()
        self.producer = KafkaJSONPublisher(
            bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
            topic=settings.PARSED_PAGE_TOPIC,
            dlq_topic=settings.PARSED_PAGE_DLQ_TOPIC,
            client_id=settings.KAFKA_CLIENT_ID,
        )

    def _normalize_url(self, url: str) -> str | None:
        cleaned = url.strip()
        if not cleaned:
            return None
        parsed = urlsplit(cleaned)
        scheme = parsed.scheme.lower()
        if scheme not in settings.CRAWLER_ALLOWED_SCHEMES or not parsed.netloc:
            return None
        path = parsed.path or "/"
        return urlunsplit(
            (
                scheme,
                parsed.netloc.lower(),
                path,
                parsed.query,
                "",
            )
        )

    def _extract_links(self, soup: BeautifulSoup, base_url: str) -> List[str]:
        links: List[str] = []
        for anchor in soup.find_all("a", href=True):
            href = anchor["href"].strip()
            if not href:
                continue
            absolute = urljoin(base_url, href)
            normalized = self._normalize_url(absolute)
            if not normalized:
                continue
            links.append(normalized)
        return links

    def _detect_language(self, soup: BeautifulSoup) -> str:
        html_tag = soup.find("html")
        lang = html_tag.get("lang") if html_tag else None
        if lang:
            return lang.split("-")[0].lower()
        return "und"

    def _handle(self, page: RawFetchedPage) -> None:
        soup = BeautifulSoup(page.html, "html.parser")
        title = (
            soup.title.string.strip() if soup.title and soup.title.string else page.url
        )[:500]
        text = soup.get_text(separator=" ", strip=True)
        links = self._extract_links(soup, page.url)
        language = self._detect_language(soup)
        parsed = ParsedPage(
            url=page.url,
            title=title,
            text=text,
            language=language,
            links=links,
            content_hash=page.content_hash,
            fetched_at=page.fetched_at,
            depth=page.depth,
        )
        self._publish(parsed)
        if links:
            self.frontier.enqueue_links(
                [DiscoveredLink(url=link, depth=page.depth + 1) for link in links]
            )
        LOG.info("Parsed url=%s links=%s", page.url, len(links))

    def _publish(self, page: ParsedPage) -> None:
        payload = {
            "url": page.url,
            "title": page.title,
            "text": page.text,
            "language": page.language,
            "links": page.links,
            "content_hash": page.content_hash,
            "fetched_at": page.fetched_at.isoformat(),
            "depth": page.depth,
        }
        self.producer.publish(payload)

    def process_batch(self, messages: List[RawFetchedPage]) -> None:
        for message in messages:
            try:
                self._handle(message)
            except Exception:
                LOG.exception("Parse failure url=%s", message.url)
                self.producer.publish_dlq(
                    {
                        "url": message.url,
                        "content_hash": message.content_hash,
                        "error": "parse_failure",
                    }
                )

    def run(self, messages: Iterable[RawFetchedPage]) -> None:
        self.process_batch(list(messages))
        self.close()

    def close(self) -> None:
        self.producer.close()


class EnrichmentWorker:
    """Consumes ParsedPage and emits EnrichedDocument."""

    def __init__(self):
        self.producer = KafkaJSONPublisher(
            bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
            topic=settings.ENRICHED_DOC_TOPIC,
            dlq_topic=settings.ENRICHED_DOC_DLQ_TOPIC,
            client_id=settings.KAFKA_CLIENT_ID,
        )

    def _dedupe_key(self, page: ParsedPage) -> str:
        return hashlib.sha256(
            f"{page.url}-{page.content_hash}".encode("utf-8")
        ).hexdigest()

    def _handle(self, page: ParsedPage) -> None:
        doc = EnrichedDocument(
            url=page.url,
            title=page.title,
            content=page.text,
            language=page.language,
            dedupe_key=self._dedupe_key(page),
            backlinks=[],
            embeddings=None,
            content_hash=page.content_hash,
            discovered_at=page.fetched_at,
            fetched_at=page.fetched_at,
            depth=page.depth,
        )
        payload = {
            "url": doc.url,
            "title": doc.title,
            "content": doc.content,
            "language": doc.language,
            "dedupe_key": doc.dedupe_key,
            "backlinks": doc.backlinks,
            "embeddings": doc.embeddings,
            "content_hash": doc.content_hash,
            "discovered_at": doc.discovered_at.isoformat(),
            "fetched_at": doc.fetched_at.isoformat(),
            "depth": doc.depth,
        }
        self.producer.publish(payload)

    def process_batch(self, messages: List[ParsedPage]) -> None:
        for message in messages:
            try:
                self._handle(message)
            except Exception:
                LOG.exception("Enrichment failure url=%s", message.url)
                self.producer.publish_dlq(
                    {
                        "url": message.url,
                        "content_hash": message.content_hash,
                        "error": "enrich_failure",
                    }
                )

    def run(self, messages: Iterable[ParsedPage]) -> None:
        self.process_batch(list(messages))
        self.close()

    def close(self) -> None:
        self.producer.close()


class BulkIndexWorker:
    """Consumes EnrichedDocument and bulk indexes into Elasticsearch."""

    def __init__(self, batch_bytes: int = 5_000_000, batch_size: int = 500):
        try:
            from elasticsearch import Elasticsearch  # type: ignore
            from elasticsearch.helpers import bulk  # type: ignore
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise RuntimeError(
                "elasticsearch client is required for BulkIndexWorker"
            ) from exc

        self._es_class = Elasticsearch
        self._bulk = bulk
        self.batch_bytes = batch_bytes
        self.batch_size = batch_size

    def _connect(self):
        return self._es_class(
            settings.ES_HOST,
            timeout=settings.ES_TIMEOUT,
            max_retries=3,
            retry_on_timeout=True,
        )

    def _action(self, doc: EnrichedDocument) -> dict:
        return {
            "_op_type": "index",
            "_index": settings.ES_INDEX,
            "_id": doc.dedupe_key,
            "_source": {
                "url": doc.url,
                "title": doc.title,
                "content": doc.content,
                "language": doc.language,
                "discovered_at": doc.discovered_at,
                "indexed_at": doc.fetched_at,
                "depth": doc.depth,
            },
        }

    def _should_flush(self, actions: List[dict], pending_bytes: int) -> bool:
        return len(actions) >= self.batch_size or pending_bytes >= self.batch_bytes

    def run(self, messages: Iterable[EnrichedDocument]) -> None:
        client = self._connect()
        actions: List[dict] = []
        pending_bytes = 0

        for message in messages:
            action = self._action(message)
            encoded = json.dumps(action, default=str)
            pending_bytes += len(encoded)
            actions.append(action)

            if self._should_flush(actions, pending_bytes):
                self._flush(client, actions)
                actions = []
                pending_bytes = 0

        if actions:
            self._flush(client, actions)

    def _flush(self, client, actions: List[dict]) -> None:
        try:
            self._bulk(client, actions)
            LOG.info("Indexed batch size=%s", len(actions))
        except Exception:
            LOG.exception("Bulk index failure for batch size=%s", len(actions))
