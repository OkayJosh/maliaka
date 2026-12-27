from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional, Tuple


@dataclass(frozen=True)
class CrawlConfig:
    user_agent: str = "web-search-mvp-crawler/1.0"
    max_depth: int = 1
    max_pages: int = 25
    max_pages_per_domain: Optional[int] = None
    per_domain_delay: float = 0.0
    same_domain_only: bool = True
    allowed_schemes: Tuple[str, ...] = ("http", "https")


@dataclass(frozen=True)
class FetchedPage:
    url: str
    html: str
    content_type: str
    fetched_at: datetime


@dataclass(frozen=True)
class DocumentEvent:
    url: str
    title: str
    content: str
    language: str
    discovered_at: datetime
    source: str = "crawler"


@dataclass(frozen=True)
class CrawlQueueEntry:
    url: str
    depth: int


@dataclass(frozen=True)
class DiscoveredLink:
    url: str
    depth: int


@dataclass(frozen=True)
class CrawlProcessedUrl:
    url: str
    depth: int
    status: str
    error_message: Optional[str] = None
    etag: Optional[str] = None
    last_modified: Optional[str] = None
    content_hash: Optional[str] = None


@dataclass(frozen=True)
class DiscoveryResult:
    events: List[DocumentEvent]
    processed_urls: List[CrawlProcessedUrl]
    discovered_links: List[DiscoveredLink]
