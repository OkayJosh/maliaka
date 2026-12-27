from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class SearchResultItem:
    id: str
    url: str
    title: str
    snippet: str
    score: float
    language: str
    indexed_at: str


@dataclass
class SearchResponseDTO:
    query: str
    page: int
    page_size: int
    total_results: int
    results: List[SearchResultItem]
    timing_ms: dict


@dataclass
class ContextPassageItem:
    url: str
    canonical_url: str
    domain: str
    title: str
    heading_path: str
    markdown: str
    char_start: int
    char_end: int
    token_count: int
    score: float
    fetched_at: str
    content_hash: str
    language: str = "en"
    author: Optional[str] = None
    published_at: Optional[str] = None


@dataclass
class ContextResponseDTO:
    query: str
    max_tokens: int
    total_tokens: int
    passages: List[ContextPassageItem] = field(default_factory=list)
    timing_ms: dict = field(default_factory=dict)
