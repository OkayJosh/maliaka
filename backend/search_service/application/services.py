from search_service.application.dto import SearchResponseDTO, SearchResultItem


def build_search_response(
    query: str, page: int, page_size: int, es_response: dict, timing_ms: dict
) -> SearchResponseDTO:
    hits = es_response.get("hits", {})
    total = hits.get("total", {}).get("value", 0)
    items = []
    for hit in hits.get("hits", []):
        src = hit.get("_source", {})
        items.append(
            SearchResultItem(
                id=hit.get("_id"),
                url=src.get("url", ""),
                title=src.get("title", ""),
                snippet=src.get("content", "")[:200],
                score=hit.get("_score", 0.0),
                language=src.get("language", "en"),
                indexed_at=src.get("indexed_at", ""),
            )
        )
    return SearchResponseDTO(
        query=query,
        page=page,
        page_size=page_size,
        total_results=total,
        results=items,
        timing_ms=timing_ms,
    )
