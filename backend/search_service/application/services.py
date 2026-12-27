import re
from typing import Any, Dict, List, Tuple
from urllib.parse import urlsplit

from search_service.application.dto import (
    ContextPassageItem,
    ContextResponseDTO,
    SearchResponseDTO,
    SearchResultItem,
)
from search_service.ingestion.chunker import estimate_tokens

_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")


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


def _score_passage(query: str, heading: str, text: str, base_score: float) -> float:
    q_clean = (query or "").strip().lower()
    q_tokens = set(_TOKEN_RE.findall(q_clean))
    if not q_tokens:
        return round(float(base_score or 0.0), 4)
    text_lower = (text or "").lower()
    heading_lower = (heading or "").lower()
    t_tokens = set(_TOKEN_RE.findall(text_lower))
    h_tokens = set(_TOKEN_RE.findall(heading_lower))
    coverage = len(q_tokens & t_tokens) / len(q_tokens)
    heading_cov = len(q_tokens & h_tokens) / len(q_tokens)
    phrase_bonus = 0.25 if q_clean and q_clean in text_lower else 0.0
    return round(
        float(base_score or 0.0) + 0.5 * coverage + 0.3 * heading_cov + phrase_bonus,
        4,
    )


def _truncate_to_token_budget(text: str, max_tokens: int) -> Tuple[str, int]:
    words = text.split()
    if not words:
        return "", 0
    approx_words = max(1, int(max_tokens / 1.3))
    trimmed = " ".join(words[:approx_words]).strip()
    return trimmed, min(max_tokens, estimate_tokens(trimmed))


def build_context_response(
    query: str,
    es_response: Dict[str, Any],
    max_tokens: int,
    timing_ms: Dict[str, Any],
) -> ContextResponseDTO:
    """
    Pure projection from Elasticsearch hits into token-budgeted cited Markdown
    passages for LLM/agent consumption (`GET /api/v1/context/`).
    """
    hits = es_response.get("hits", {}).get("hits", [])
    candidates: List[ContextPassageItem] = []

    for hit in hits:
        src = hit.get("_source", {})
        base_score = float(hit.get("_score") or 0.0)
        url = src.get("url", "")
        canonical_url = src.get("canonical_url") or url
        domain = (
            src.get("domain")
            or urlsplit(canonical_url).netloc.lower().removeprefix("www.")
        )
        title = src.get("title") or url
        fetched_at = str(src.get("indexed_at") or src.get("fetched_at") or "")
        content_hash = str(src.get("content_hash") or "")
        language = str(src.get("language") or "en")
        author = src.get("author")
        published_at = src.get("published_at")

        doc_chunks = src.get("chunks") or []
        if doc_chunks:
            for chunk in doc_chunks:
                chunk_text = str(chunk.get("text") or "").strip()
                if not chunk_text:
                    continue
                heading_path = str(
                    chunk.get("heading_path") or chunk.get("heading") or ""
                )
                tok_count = int(chunk.get("token_count") or estimate_tokens(chunk_text))
                score = _score_passage(query, heading_path, chunk_text, base_score)
                candidates.append(
                    ContextPassageItem(
                        url=url,
                        canonical_url=canonical_url,
                        domain=domain,
                        title=title,
                        heading_path=heading_path,
                        markdown=chunk_text,
                        char_start=int(chunk.get("char_start") or 0),
                        char_end=int(chunk.get("char_end") or len(chunk_text)),
                        token_count=tok_count,
                        score=score,
                        fetched_at=fetched_at,
                        content_hash=content_hash,
                        language=language,
                        author=author,
                        published_at=published_at,
                    )
                )
        else:
            fallback_md = str(src.get("markdown") or src.get("content") or "").strip()
            if not fallback_md:
                continue
            tok_count = estimate_tokens(fallback_md)
            score = _score_passage(query, title, fallback_md, base_score)
            candidates.append(
                ContextPassageItem(
                    url=url,
                    canonical_url=canonical_url,
                    domain=domain,
                    title=title,
                    heading_path=title,
                    markdown=fallback_md,
                    char_start=0,
                    char_end=len(fallback_md),
                    token_count=tok_count,
                    score=score,
                    fetched_at=fetched_at,
                    content_hash=content_hash,
                    language=language,
                    author=author,
                    published_at=published_at,
                )
            )

    candidates.sort(key=lambda item: item.score, reverse=True)

    packed: List[ContextPassageItem] = []
    used_tokens = 0
    for passage in candidates:
        if used_tokens + passage.token_count <= max_tokens:
            packed.append(passage)
            used_tokens += passage.token_count
        elif not packed and max_tokens > 0:
            trimmed_text, trimmed_tokens = _truncate_to_token_budget(
                passage.markdown, max_tokens
            )
            if trimmed_text:
                packed.append(
                    ContextPassageItem(
                        url=passage.url,
                        canonical_url=passage.canonical_url,
                        domain=passage.domain,
                        title=passage.title,
                        heading_path=passage.heading_path,
                        markdown=trimmed_text,
                        char_start=passage.char_start,
                        char_end=passage.char_start + len(trimmed_text),
                        token_count=trimmed_tokens,
                        score=passage.score,
                        fetched_at=passage.fetched_at,
                        content_hash=passage.content_hash,
                        language=passage.language,
                        author=passage.author,
                        published_at=passage.published_at,
                    )
                )
                used_tokens += trimmed_tokens
            break

    return ContextResponseDTO(
        query=query,
        max_tokens=max_tokens,
        total_tokens=used_tokens,
        passages=packed,
        timing_ms=timing_ms,
    )
