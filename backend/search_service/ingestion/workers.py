import asyncio
import hashlib
import json
import logging
import time
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx
from bs4 import BeautifulSoup
from django.conf import settings

from search_service.ingestion.blob_store import BlobStore, build_blob_store
from search_service.ingestion.entities import CrawlProcessedUrl, DiscoveredLink
from search_service.ingestion.events import (
    EnrichedDocument,
    ParsedPage,
    RawFetchRequest,
    RawFetchedPage,
)
from search_service.ingestion.frontier import DjangoCrawlFrontier, FrontierConfig
from search_service.ingestion.publishers import KafkaJSONPublisher
from search_service.ingestion.robots import RobotsCache

LOG = logging.getLogger(__name__)


def canonicalize_url(url: str) -> str:
    """Normalize a URL into a stable canonical form for deduplication and upserts."""
    cleaned = url.strip()
    parsed = urlsplit(cleaned)
    if not parsed.scheme or not parsed.netloc:
        return cleaned
    path = parsed.path or "/"
    return urlunsplit(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            path,
            parsed.query,
            "",
        )
    )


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
    """
    Consumes RawFetchRequest messages, enforces robots.txt + per-domain politeness,
    uses conditional GETs, persists raw HTML in the blob store, and emits lightweight
    blob-keyed RawFetchedPage messages.
    """

    def __init__(
        self,
        concurrency: int = 20,
        timeout: float = 10.0,
        per_domain_delay: Optional[float] = None,
        robots: Optional[RobotsCache] = None,
        blob_store: Optional[BlobStore] = None,
    ):
        self.concurrency = concurrency
        self.timeout = timeout
        self.per_domain_delay = (
            float(per_domain_delay)
            if per_domain_delay is not None
            else float(getattr(settings, "CRAWLER_PER_DOMAIN_DELAY_SECONDS", 0.5))
        )
        self.frontier = _build_frontier()
        self.blob_store: BlobStore = blob_store or build_blob_store()
        self.robots = robots or RobotsCache(user_agent=settings.CRAWLER_USER_AGENT)
        self.producer = KafkaJSONPublisher(
            bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
            topic=settings.RAW_FETCHED_TOPIC,
            dlq_topic=settings.RAW_FETCHED_DLQ_TOPIC,
            client_id=settings.KAFKA_CLIENT_ID,
        )
        self._domain_last_fetch: Dict[str, float] = {}

    @staticmethod
    def _domain_for(url: str) -> str:
        return urlsplit(url).netloc.lower()

    async def _respect_politeness(
        self,
        domain: str,
        delay_seconds: float,
        domain_locks: Dict[str, asyncio.Lock],
    ) -> None:
        if delay_seconds <= 0 or not domain:
            return
        lock = domain_locks.setdefault(domain, asyncio.Lock())
        async with lock:
            last_ts = self._domain_last_fetch.get(domain)
            now = time.monotonic()
            if last_ts is not None:
                wait_for = delay_seconds - (now - last_ts)
                if wait_for > 0:
                    await asyncio.sleep(wait_for)
            self._domain_last_fetch[domain] = time.monotonic()

    async def _fetch(
        self,
        client: httpx.AsyncClient,
        req: RawFetchRequest,
        cache_meta: Dict[str, str],
        domain_locks: Dict[str, asyncio.Lock],
    ) -> CrawlProcessedUrl:
        start = time.time()
        try:
            ignore_robots = getattr(settings, "CRAWLER_IGNORE_ROBOTS", False)
            robots_delay: Optional[float] = None
            if not ignore_robots:
                allowed = await asyncio.to_thread(self.robots.is_allowed, req.url)
                if not allowed:
                    LOG.info("Skipping url=%s disallowed by robots.txt", req.url)
                    return CrawlProcessedUrl(
                        url=req.url,
                        depth=req.depth,
                        status="skipped",
                        error_message="Disallowed by robots.txt",
                    )
                robots_delay = await asyncio.to_thread(self.robots.crawl_delay, req.url)

            effective_delay = max(self.per_domain_delay, robots_delay or 0.0)
            await self._respect_politeness(
                self._domain_for(req.url), effective_delay, domain_locks
            )

            request_headers: Dict[str, str] = {
                "User-Agent": settings.CRAWLER_USER_AGENT
            }
            if cache_meta.get("etag"):
                request_headers["If-None-Match"] = cache_meta["etag"]
            if cache_meta.get("last_modified"):
                request_headers["If-Modified-Since"] = cache_meta["last_modified"]

            resp = await client.get(
                req.url,
                headers=request_headers,
                timeout=self.timeout,
            )

            status_code = getattr(resp, "status_code", 200)
            if status_code == 304:
                LOG.info(
                    "Not modified (304) url=%s in %sms",
                    req.url,
                    int((time.time() - start) * 1000),
                )
                return CrawlProcessedUrl(
                    url=req.url,
                    depth=req.depth,
                    status="completed",
                    etag=resp.headers.get("ETag") or cache_meta.get("etag") or None,
                    last_modified=resp.headers.get("Last-Modified")
                    or cache_meta.get("last_modified")
                    or None,
                    content_hash=cache_meta.get("content_hash") or None,
                )

            resp.raise_for_status()
            html = resp.text
            content_type = (
                resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
            )
            etag = resp.headers.get("ETag") or ""
            last_modified = resp.headers.get("Last-Modified") or ""
            content_hash, blob_key = self.blob_store.save_html(html)

            previous_hash = cache_meta.get("content_hash") or ""
            if previous_hash and previous_hash == content_hash:
                LOG.info(
                    "Unchanged content skipped url=%s hash=%s in %sms",
                    req.url,
                    content_hash[:8],
                    int((time.time() - start) * 1000),
                )
                return CrawlProcessedUrl(
                    url=req.url,
                    depth=req.depth,
                    status="completed",
                    etag=etag or None,
                    last_modified=last_modified or None,
                    content_hash=content_hash,
                )

            fetched_at = datetime.utcnow()
            fetched = RawFetchedPage(
                url=req.url,
                headers=dict(resp.headers),
                content_type=content_type,
                fetched_at=fetched_at,
                content_hash=content_hash,
                depth=req.depth,
                blob_key=blob_key,
            )
            self._publish_fetched(fetched)
            LOG.info(
                "Fetched url=%s hash=%s blob_key=%s in %sms",
                req.url,
                content_hash[:8],
                blob_key,
                int((time.time() - start) * 1000),
            )
            return CrawlProcessedUrl(
                url=req.url,
                depth=req.depth,
                status="completed",
                etag=etag or None,
                last_modified=last_modified or None,
                content_hash=content_hash,
            )
        except Exception as exc:
            LOG.exception("Fetch failure url=%s", req.url)
            self._publish_dlq(req, exc)
            return CrawlProcessedUrl(
                url=req.url,
                depth=req.depth,
                status="failed",
                error_message=str(exc),
            )

    def _publish_fetched(self, page: RawFetchedPage) -> None:
        payload = {
            "url": page.url,
            "blob_key": page.blob_key,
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

    def process_batch(self, messages: List[RawFetchRequest]) -> None:
        if not messages:
            return

        cache_by_url = self.frontier.get_cache_metadata([msg.url for msg in messages])

        async def _runner() -> List[CrawlProcessedUrl]:
            domain_locks: Dict[str, asyncio.Lock] = {}
            async with httpx.AsyncClient(follow_redirects=True) as client:
                sem = asyncio.Semaphore(self.concurrency)

                async def _bounded_fetch(req: RawFetchRequest) -> CrawlProcessedUrl:
                    async with sem:
                        return await self._fetch(
                            client,
                            req,
                            cache_by_url.get(req.url, {}),
                            domain_locks,
                        )

                return list(
                    await asyncio.gather(*[_bounded_fetch(msg) for msg in messages])
                )

        processed = asyncio.run(_runner())
        if processed:
            self.frontier.mark_processed(processed)

    def run(self, messages: Iterable[RawFetchRequest]) -> None:
        self.process_batch(list(messages))
        self.close()

    def close(self) -> None:
        self.producer.close()


class ParseWorker:
    """Consumes blob-keyed RawFetchedPage messages and emits ParsedPage."""

    def __init__(self, blob_store: Optional[BlobStore] = None):
        self.frontier = _build_frontier()
        self.blob_store: BlobStore = blob_store or build_blob_store()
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

    def _resolve_html(self, page: RawFetchedPage) -> str:
        if page.html is not None:
            return page.html
        lookup_key = page.blob_key or page.content_hash
        html = self.blob_store.read_html(lookup_key) if lookup_key else None
        if html is None:
            raise FileNotFoundError(
                f"Raw HTML blob not found for url={page.url} key={lookup_key}"
            )
        return html

    def _handle(self, page: RawFetchedPage) -> None:
        html = self._resolve_html(page)
        soup = BeautifulSoup(html, "html.parser")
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
            except Exception as exc:
                LOG.exception("Parse failure url=%s", message.url)
                self.producer.publish_dlq(
                    {
                        "url": message.url,
                        "blob_key": message.blob_key,
                        "content_hash": message.content_hash,
                        "error": str(exc),
                    }
                )

    def run(self, messages: Iterable[RawFetchedPage]) -> None:
        self.process_batch(list(messages))
        self.close()

    def close(self) -> None:
        self.producer.close()


class EnrichmentWorker:
    """Consumes ParsedPage and emits EnrichedDocument with URL-based upsert keys."""

    def __init__(self):
        self.producer = KafkaJSONPublisher(
            bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
            topic=settings.ENRICHED_DOC_TOPIC,
            dlq_topic=settings.ENRICHED_DOC_DLQ_TOPIC,
            client_id=settings.KAFKA_CLIENT_ID,
        )

    def _dedupe_key(self, page: ParsedPage) -> str:
        """Key Elasticsearch _id on canonical URL hash so recrawls upsert in place."""
        canonical = canonicalize_url(page.url)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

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
            except Exception as exc:
                LOG.exception("Enrichment failure url=%s", message.url)
                self.producer.publish_dlq(
                    {
                        "url": message.url,
                        "content_hash": message.content_hash,
                        "error": str(exc),
                    }
                )

    def run(self, messages: Iterable[ParsedPage]) -> None:
        self.process_batch(list(messages))
        self.close()

    def close(self) -> None:
        self.producer.close()


class BulkIndexWorker:
    """Consumes EnrichedDocument, bulk indexes into Elasticsearch, and routes errors to DLQ."""

    def __init__(
        self,
        batch_bytes: int = 5_000_000,
        batch_size: int = 500,
        dlq_publisher: Optional[Any] = None,
    ):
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
        self._dlq_publisher = dlq_publisher

    def _get_dlq_publisher(self) -> Optional[Any]:
        if self._dlq_publisher is None:
            try:
                self._dlq_publisher = KafkaJSONPublisher(
                    bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
                    topic=settings.INDEX_REQUEST_TOPIC,
                    dlq_topic=settings.INDEX_REQUEST_DLQ_TOPIC,
                    client_id=settings.KAFKA_CLIENT_ID,
                )
            except RuntimeError:
                LOG.warning(
                    "kafka-python unavailable; BulkIndexWorker DLQ publishing disabled"
                )
                return None
        return self._dlq_publisher

    def _publish_dlq(self, payload: Dict[str, Any]) -> None:
        publisher = self._get_dlq_publisher()
        if publisher is not None:
            publisher.publish_dlq(payload)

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
                "content_hash": doc.content_hash,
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

    @staticmethod
    def _serialize_action(action: dict) -> dict:
        return json.loads(json.dumps(action, default=str))

    def _flush(self, client, actions: List[dict]) -> None:
        actions_by_id = {action["_id"]: action for action in actions}
        try:
            result = self._bulk(
                client,
                actions,
                raise_on_error=False,
                raise_on_exception=False,
            )
            success_count = len(actions)
            errors: List[Any] = []
            if isinstance(result, tuple) and len(result) == 2:
                success_count, errors = result
            if errors:
                for item in errors:
                    op_name = next(iter(item.keys()), "index") if isinstance(item, dict) else "index"
                    detail = item.get(op_name, {}) if isinstance(item, dict) else {"error": str(item)}
                    doc_id = detail.get("_id")
                    original = actions_by_id.get(doc_id)
                    source = (original or {}).get("_source", {})
                    self._publish_dlq(
                        {
                            "_id": doc_id,
                            "url": source.get("url"),
                            "status": detail.get("status"),
                            "error": detail.get("error") or str(item),
                            "action": self._serialize_action(original)
                            if original
                            else None,
                        }
                    )
                LOG.warning(
                    "Indexed batch succeeded=%s failed=%s (routed to DLQ)",
                    success_count,
                    len(errors),
                )
            else:
                LOG.info("Indexed batch size=%s", success_count)
        except Exception as exc:
            LOG.exception("Bulk index failure for batch size=%s", len(actions))
            for action in actions:
                source = action.get("_source", {})
                self._publish_dlq(
                    {
                        "_id": action.get("_id"),
                        "url": source.get("url"),
                        "error": str(exc),
                        "action": self._serialize_action(action),
                    }
                )

    def close(self) -> None:
        if self._dlq_publisher is not None:
            self._dlq_publisher.close()
