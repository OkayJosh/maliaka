from dataclasses import dataclass, field
import logging
import time
from typing import Any, Dict, List, Optional, Tuple

from django.conf import settings
from elasticsearch_dsl import Q

from search_service.documents import IndexedDocument
from search_service.infrastructure.hybrid_ranking import (
    reciprocal_rank_fusion,
    rerank_hits,
)
from search_service.ingestion.embeddings import (
    EmbeddingProvider,
    build_embedding_provider,
)

LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class SearchFilters:
    """Optional vertical search & freshness filters applied to BM25 and kNN queries."""

    include_domains: List[str] = field(default_factory=list)
    exclude_domains: List[str] = field(default_factory=list)
    language: Optional[str] = None
    published_after: Optional[str] = None
    indexed_after: Optional[str] = None
    source_type: Optional[str] = None

    def is_empty(self) -> bool:
        return not any(
            (
                self.include_domains,
                self.exclude_domains,
                self.language,
                self.published_after,
                self.indexed_after,
                self.source_type,
            )
        )


def build_filter_clauses(
    filters: Optional[SearchFilters],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Build Elasticsearch bool `filter` and `must_not` clause lists."""
    if filters is None or filters.is_empty():
        return [], []

    must_filters: List[Dict[str, Any]] = []
    must_not_filters: List[Dict[str, Any]] = []

    if filters.include_domains:
        normalized = [
            d.strip().lower().removeprefix("www.")
            for d in filters.include_domains
            if d and d.strip()
        ]
        if normalized:
            must_filters.append({"terms": {"domain": normalized}})

    if filters.exclude_domains:
        normalized = [
            d.strip().lower().removeprefix("www.")
            for d in filters.exclude_domains
            if d and d.strip()
        ]
        if normalized:
            must_not_filters.append({"terms": {"domain": normalized}})

    if filters.language:
        must_filters.append({"term": {"language": filters.language.strip().lower()}})

    if filters.source_type:
        must_filters.append(
            {"term": {"source_type": filters.source_type.strip().lower()}}
        )

    if filters.published_after:
        must_filters.append(
            {"range": {"published_at": {"gte": filters.published_after}}}
        )

    if filters.indexed_after:
        must_filters.append({"range": {"indexed_at": {"gte": filters.indexed_after}}})

    return must_filters, must_not_filters


def _build_bm25_query(query: str, filters: Optional[SearchFilters]):
    base_query = Q(
        "multi_match",
        query=query,
        fields=["title^2", "markdown^1.2", "content", "url"],
        fuzziness="auto",
    )
    must_filters, must_not_filters = build_filter_clauses(filters)
    if not must_filters and not must_not_filters:
        return base_query
    bool_kwargs: Dict[str, Any] = {"must": [base_query]}
    if must_filters:
        bool_kwargs["filter"] = must_filters
    if must_not_filters:
        bool_kwargs["must_not"] = must_not_filters
    return Q("bool", **bool_kwargs)


def _execute_bm25(
    query: str,
    filters: Optional[SearchFilters],
    start_idx: int,
    end_idx: int,
    index_name: Optional[str] = None,
) -> Dict[str, Any]:
    es_query = _build_bm25_query(query, filters)
    search_obj = (
        IndexedDocument.search(index=index_name)
        if index_name
        else IndexedDocument.search()
    )
    search = search_obj.query(es_query)[start_idx:end_idx]
    response = search.execute()
    return response.to_dict()


def _execute_knn(
    query: str,
    filters: Optional[SearchFilters],
    k: int,
    embedding_provider: Optional[EmbeddingProvider] = None,
    index_name: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    provider = embedding_provider or build_embedding_provider()
    if provider is None:
        return None

    vector = provider.embed(query)
    if not vector or not any(vector):
        return None

    knn_body: Dict[str, Any] = {
        "field": "embeddings",
        "query_vector": vector,
        "k": k,
        "num_candidates": max(50, k * 4),
    }
    must_filters, must_not_filters = build_filter_clauses(filters)
    if must_filters or must_not_filters:
        bool_filter: Dict[str, Any] = {}
        if must_filters:
            bool_filter["filter"] = must_filters
        if must_not_filters:
            bool_filter["must_not"] = must_not_filters
        knn_body["filter"] = {"bool": bool_filter}

    search_obj = (
        IndexedDocument.search(index=index_name)
        if index_name
        else IndexedDocument.search()
    )
    search = search_obj.extra(knn=knn_body, size=k)
    response = search.execute()
    return response.to_dict()


def search_documents(
    query: str,
    page: int = 1,
    page_size: int = 10,
    *,
    filters: Optional[SearchFilters] = None,
    mode: str = "bm25",
    rerank: bool = False,
    embedding_provider: Optional[EmbeddingProvider] = None,
    index_name: Optional[str] = None,
):
    """
    Execute lexical (bm25), semantic (vector), or hybrid (BM25 + kNN via RRF)
    retrieval with optional domain/language/freshness filters, collection alias,
    and reranking.
    """
    start = time.time()
    normalized_mode = (mode or "bm25").lower().strip()
    start_idx = (page - 1) * page_size
    end_idx = page * page_size

    if normalized_mode == "bm25" and not rerank:
        payload = _execute_bm25(
            query, filters, start_idx, end_idx, index_name=index_name
        )
        elapsed_ms = int((time.time() - start) * 1000)
        return payload, {"total": elapsed_ms}

    candidate_size = max(end_idx, min(100, page_size * 4))

    if normalized_mode == "bm25":
        bm25_resp = _execute_bm25(
            query, filters, 0, candidate_size, index_name=index_name
        )
        hits = bm25_resp.get("hits", {}).get("hits", [])
        total = bm25_resp.get("hits", {}).get("total", {"value": len(hits)})
        if rerank and hits:
            hits = rerank_hits(query, hits)
        payload = {"hits": {"total": total, "hits": hits[start_idx:end_idx]}}
    elif normalized_mode == "vector":
        knn_resp = _execute_knn(
            query,
            filters,
            candidate_size,
            embedding_provider=embedding_provider,
            index_name=index_name,
        )
        hits = (knn_resp or {}).get("hits", {}).get("hits", [])
        if rerank and hits:
            hits = rerank_hits(query, hits)
        payload = {
            "hits": {
                "total": {"value": len(hits)},
                "hits": hits[start_idx:end_idx],
            }
        }
    else:
        # Hybrid: BM25 + kNN fused with Reciprocal Rank Fusion
        bm25_resp = _execute_bm25(
            query, filters, 0, candidate_size, index_name=index_name
        )
        bm25_hits = bm25_resp.get("hits", {}).get("hits", [])

        knn_hits: List[Dict[str, Any]] = []
        try:
            knn_resp = _execute_knn(
                query,
                filters,
                candidate_size,
                embedding_provider=embedding_provider,
                index_name=index_name,
            )
            if knn_resp:
                knn_hits = knn_resp.get("hits", {}).get("hits", [])
        except Exception as exc:
            LOG.warning("Hybrid kNN leg failed; falling back to BM25 (%s)", exc)

        ranked_lists = [bm25_hits] + ([knn_hits] if knn_hits else [])
        rrf_k = int(getattr(settings, "HYBRID_RRF_K", 60))
        fused = reciprocal_rank_fusion(ranked_lists, k=rrf_k)
        if rerank and fused:
            fused = rerank_hits(query, fused)

        bm25_total = bm25_resp.get("hits", {}).get("total", {}).get("value", 0)
        payload = {
            "hits": {
                "total": {"value": max(bm25_total, len(fused))},
                "hits": fused[start_idx:end_idx],
            }
        }

    elapsed_ms = int((time.time() - start) * 1000)
    return payload, {"total": elapsed_ms}


def get_search_suggestions(query: str, limit: int = 5):
    if not query or not query.strip():
        return []

    base_query = Q(
        "multi_match",
        query=query,
        fields=["title^2", "content", "url"],
        fuzziness="auto",
    )

    search = (
        IndexedDocument.search()
        .query(base_query)[:limit]
        .source(includes=["title", "url"])
    )
    response = search.execute()

    suggestions = []
    for hit in response:
        hit_data = hit.to_dict()
        src = hit_data.get("_source", {})
        title = src.get("title")
        url = src.get("url")
        if title:
            suggestions.append(title)
        elif url:
            suggestions.append(url)
    return suggestions
