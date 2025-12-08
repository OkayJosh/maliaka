from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional


@dataclass(frozen=True)
class RawFetchRequest:
    """Token emitted by the frontier to request a fetch."""

    url: str
    depth: int = 0
    requested_at: datetime = field(default_factory=datetime.utcnow)


@dataclass(frozen=True)
class RawFetchedPage:
    """Raw HTML payload produced by fetchers."""

    url: str
    html: str
    headers: Dict[str, str]
    content_type: str
    fetched_at: datetime
    content_hash: str
    depth: int = 0


@dataclass(frozen=True)
class ParsedPage:
    """Structured page representation after HTML parsing/cleanup."""

    url: str
    title: str
    text: str
    language: str
    links: List[str]
    content_hash: str
    fetched_at: datetime
    depth: int = 0


@dataclass(frozen=True)
class EnrichedDocument:
    """Normalized document ready for indexing and downstream enrichment."""

    url: str
    title: str
    content: str
    language: str
    dedupe_key: str
    backlinks: List[str]
    embeddings: Optional[List[float]]
    content_hash: str
    discovered_at: datetime
    fetched_at: datetime
    depth: int = 0


@dataclass(frozen=True)
class IndexRequest:
    """Indexing unit consumed by the bulk indexer."""

    url: str
    title: str
    content: str
    language: str
    dedupe_key: str
    discovered_at: datetime
    fetched_at: datetime
    depth: int = 0
