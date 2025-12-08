from dataclasses import dataclass
from typing import List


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
