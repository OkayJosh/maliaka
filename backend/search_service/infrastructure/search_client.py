import time

from elasticsearch_dsl import Q

from search_service.documents import IndexedDocument


def search_documents(query: str, page: int = 1, page_size: int = 10):
    start = time.time()

    base_query = Q(
        "multi_match",
        query=query,
        fields=["title^2", "content", "url"],
        fuzziness="auto",
    )

    search = IndexedDocument.search().query(base_query)[
        (page - 1) * page_size : page * page_size
    ]
    response = search.execute()

    elapsed_ms = int((time.time() - start) * 1000)
    return response.to_dict(), {"total": elapsed_ms}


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
