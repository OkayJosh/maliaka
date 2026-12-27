from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class RawFetchRequest:
    """Token emitted by the frontier to request a fetch."""

    url: str
    depth: int = 0
    requested_at: datetime = field(default_factory=datetime.utcnow)


@dataclass(frozen=True)
class RawFetchedPage:
    """
    Lightweight reference to a fetched HTML page stored in the blob store.

    `blob_key` is the canonical storage pointer passed over Kafka; `html` is
    optional and only populated for legacy/in-memory callers.
    """

    url: str
    headers: Dict[str, str] = field(default_factory=dict)
    content_type: str = ""
    fetched_at: datetime = field(default_factory=datetime.utcnow)
    content_hash: str = ""
    depth: int = 0
    blob_key: Optional[str] = None
    html: Optional[str] = None


@dataclass(frozen=True)
class ParsedPage:
    """Structured page representation after boilerplate removal and Markdown extraction."""

    url: str
    title: str
    text: str
    language: str
    links: List[str]
    content_hash: str
    fetched_at: datetime
    depth: int = 0
    markdown: str = ""
    canonical_url: Optional[str] = None
    domain: str = ""
    author: Optional[str] = None
    published_at: Optional[str] = None
    modified_at: Optional[str] = None
    source_type: str = "crawler"


@dataclass(frozen=True)
class EnrichedDocument:
    """Normalized, chunked, quality-scored document ready for indexing."""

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
    markdown: str = ""
    canonical_url: Optional[str] = None
    domain: str = ""
    author: Optional[str] = None
    published_at: Optional[str] = None
    modified_at: Optional[str] = None
    source_type: str = "crawler"
    chunks: List[Dict[str, Any]] = field(default_factory=list)
    simhash: str = ""
    quality_score: float = 1.0
    authority_score: float = 0.0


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
