from collections import deque
from datetime import datetime
import logging
import time
from typing import Iterable, List, Optional, Protocol, Sequence, Set, Tuple, Union
from urllib.parse import urldefrag, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from search_service.ingestion.entities import (
    CrawlConfig,
    CrawlProcessedUrl,
    DiscoveryResult,
    DiscoveredLink,
    DocumentEvent,
    FetchedPage,
)
from search_service.ingestion.fetchers import PageFetcher, RequestsPageFetcher
from search_service.ingestion.publishers import DocumentEventPublisher
from search_service.ingestion.robots import RobotsCache

LOG = logging.getLogger(__name__)
MAX_CONTENT_LENGTH = 20_000
SeedInput = Union[str, Tuple[str, int]]


class RobotsPolicy(Protocol):
    def is_allowed(self, url: str) -> bool:
        raise NotImplementedError


class PageDiscoveryCrawler:
    """Coordinates discovery, extraction, and publishing of crawled documents."""

    def __init__(
        self,
        publisher: DocumentEventPublisher,
        config: Optional[CrawlConfig] = None,
        fetcher: Optional[PageFetcher] = None,
        robots_policy: Optional[RobotsPolicy] = None,
    ):
        self.config = config or CrawlConfig()
        user_agent = self.config.user_agent
        self.publisher = publisher
        self.fetcher = fetcher or RequestsPageFetcher(user_agent=user_agent)
        self.robots_policy = robots_policy or RobotsCache(user_agent=user_agent)

    def discover(self, seed_urls: Iterable[SeedInput]) -> DiscoveryResult:
        queue = deque(self._prepare_seeds(seed_urls))
        visited: Set[str] = set()
        events: List[DocumentEvent] = []
        processed_urls: List[CrawlProcessedUrl] = []
        discovered_links: List[DiscoveredLink] = []
        processed = 0
        domain_counts: dict[str, int] = {}
        last_fetch_time: dict[str, float] = {}

        while queue:
            if self.config.max_pages is not None and processed >= self.config.max_pages:
                break

            url, depth, origin_domain = queue.popleft()
            if url in visited:
                continue
            visited.add(url)

            current_domain = self._domain(url)
            if (
                self.config.max_pages_per_domain is not None
                and domain_counts.get(current_domain, 0)
                >= self.config.max_pages_per_domain
            ):
                processed_urls.append(
                    CrawlProcessedUrl(
                        url=url,
                        depth=depth,
                        status="skipped",
                        error_message="per_domain_budget",
                    )
                )
                continue

            if depth > self.config.max_depth:
                processed_urls.append(
                    CrawlProcessedUrl(
                        url=url,
                        depth=depth,
                        status="skipped",
                        error_message="max_depth",
                    )
                )
                continue
            if not self.robots_policy.is_allowed(url):
                LOG.debug("Skipping url=%s due to robots policy", url)
                processed_urls.append(
                    CrawlProcessedUrl(
                        url=url,
                        depth=depth,
                        status="skipped",
                        error_message="robots.txt",
                    )
                )
                continue

            if self.config.per_domain_delay > 0.0:
                last_fetch = last_fetch_time.get(current_domain)
                if last_fetch is not None:
                    wait_for = self.config.per_domain_delay - (time.time() - last_fetch)
                    if wait_for > 0:
                        time.sleep(wait_for)
                last_fetch_time[current_domain] = time.time()

            try:
                page = self.fetcher.fetch(url)
            except Exception as exc:
                LOG.debug("Failed to fetch url=%s exc=%s", url, exc)
                processed_urls.append(
                    CrawlProcessedUrl(
                        url=url, depth=depth, status="failed", error_message=str(exc)
                    )
                )
                continue

            if not self._is_supported_content(page):
                processed_urls.append(
                    CrawlProcessedUrl(
                        url=url,
                        depth=depth,
                        status="skipped",
                        error_message="unsupported_content",
                    )
                )
                continue

            event, links = self._build_event_and_links(page)
            self.publisher.publish(event)
            events.append(event)
            processed_urls.append(
                CrawlProcessedUrl(url=url, depth=depth, status="completed")
            )
            processed += 1
            domain_counts[current_domain] = domain_counts.get(current_domain, 0) + 1

            next_depth = depth + 1
            if next_depth > self.config.max_depth:
                continue

            for link in links:
                if link in visited:
                    continue
                link_domain = self._domain(link)
                if self.config.same_domain_only and link_domain != origin_domain:
                    continue
                discovered_links.append(DiscoveredLink(url=link, depth=next_depth))
                if (
                    self.config.max_pages_per_domain is not None
                    and domain_counts.get(link_domain, 0)
                    >= self.config.max_pages_per_domain
                ):
                    continue
                queue.append((link, next_depth, origin_domain))

        return DiscoveryResult(
            events=events,
            processed_urls=processed_urls,
            discovered_links=discovered_links,
        )

    def _prepare_seeds(
        self, seeds: Iterable[SeedInput]
    ) -> Sequence[Tuple[str, int, str]]:
        prepared = []
        for raw_url in seeds:
            if isinstance(raw_url, tuple):
                candidate_url, depth = raw_url
            else:
                candidate_url, depth = raw_url, 0
            normalized = self._normalize_url(candidate_url)
            if not normalized:
                continue
            prepared.append((normalized, max(depth, 0), self._domain(normalized)))
        return prepared

    def _build_event_and_links(
        self, page: FetchedPage
    ) -> Tuple[DocumentEvent, Set[str]]:
        soup = BeautifulSoup(page.html, "html.parser")
        title = (
            soup.title.string.strip() if soup.title and soup.title.string else page.url
        )[:500]
        text = soup.get_text(separator=" ", strip=True)
        if len(text) > MAX_CONTENT_LENGTH:
            text = text[:MAX_CONTENT_LENGTH]
        language = self._detect_language(soup)
        event = DocumentEvent(
            url=page.url,
            title=title,
            content=text,
            language=language,
            discovered_at=datetime.utcnow(),
        )
        links = self._extract_links(soup, page.url)
        return event, links

    def _extract_links(self, soup: BeautifulSoup, base_url: str) -> Set[str]:
        links: Set[str] = set()
        base_scheme = urlsplit(base_url).scheme or "http"
        for anchor in soup.find_all("a", href=True):
            href = anchor["href"].strip()
            if not href:
                continue
            coerced = self._coerce_schemeless_href(href, base_scheme)
            candidate = coerced if coerced is not None else urljoin(base_url, href)
            normalized = self._normalize_url(candidate)
            if normalized:
                links.add(normalized)
        return links

    @staticmethod
    def _coerce_schemeless_href(href: str, default_scheme: str) -> Optional[str]:
        """Handle href values missing a scheme that point at an external host."""
        parsed = urlsplit(href)
        if parsed.scheme or parsed.netloc:
            return None
        if href.startswith("//"):
            return f"{default_scheme}:{href}"
        if href.startswith(("/", "./", "../", "#", "?")):
            return None
        first_segment = parsed.path.split("/", 1)[0]
        if "." not in first_segment:
            return None
        suffix = first_segment.rsplit(".", 1)[-1].lower()
        file_extensions = {
            "html",
            "htm",
            "php",
            "asp",
            "aspx",
            "jsp",
            "pdf",
            "png",
            "jpg",
            "jpeg",
            "gif",
            "svg",
            "webp",
            "css",
            "js",
            "json",
            "xml",
            "txt",
            "csv",
            "zip",
        }
        if suffix in file_extensions:
            return None
        return f"{default_scheme}://{href.lstrip('/')}"

    def _normalize_url(self, url: str) -> Optional[str]:
        if not url:
            return None
        cleaned = url.strip()
        if not cleaned:
            return None
        cleaned, _ = urldefrag(cleaned)
        parsed = urlsplit(cleaned)
        scheme = parsed.scheme.lower()
        if scheme not in self.config.allowed_schemes:
            return None
        if not parsed.netloc:
            return None
        path = parsed.path or "/"
        normalized = urlunsplit(
            (
                scheme,
                parsed.netloc.lower(),
                path,
                parsed.query,
                "",
            )
        )
        return normalized

    @staticmethod
    def _domain(url: str) -> str:
        return urlsplit(url).netloc.lower()

    @staticmethod
    def _detect_language(soup: BeautifulSoup) -> str:
        html_tag = soup.find("html")
        lang = html_tag.get("lang") if html_tag else None
        if lang:
            return lang.split("-")[0].lower()
        return "und"

    @staticmethod
    def _is_supported_content(page: FetchedPage) -> bool:
        return not page.content_type or page.content_type in {
            "text/html",
            "application/xhtml+xml",
        }
