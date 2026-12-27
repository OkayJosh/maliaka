import re
from typing import Any, Callable, Dict, List, Optional, Sequence

_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")


def reciprocal_rank_fusion(
    ranked_lists: Sequence[Sequence[Dict[str, Any]]],
    k: int = 60,
) -> List[Dict[str, Any]]:
    """
    Combine multiple ranked Elasticsearch hit lists using Reciprocal Rank Fusion.

    Each hit is keyed by `_id` (falling back to `_source.url`). The fused list is
    sorted descending by RRF score, with `_score` updated to the fused score.
    """
    scores: Dict[str, float] = {}
    hits_by_id: Dict[str, Dict[str, Any]] = {}

    for hit_list in ranked_lists:
        for rank, hit in enumerate(hit_list, start=1):
            doc_id = str(
                hit.get("_id") or hit.get("_source", {}).get("url") or f"rank-{rank}"
            )
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank)
            if doc_id not in hits_by_id:
                hits_by_id[doc_id] = dict(hit)

    fused: List[Dict[str, Any]] = []
    for doc_id, rrf_score in sorted(
        scores.items(), key=lambda pair: pair[1], reverse=True
    ):
        merged = dict(hits_by_id[doc_id])
        merged["_score"] = round(rrf_score, 6)
        fused.append(merged)
    return fused


def _default_rerank_score(query: str, hit: Dict[str, Any]) -> float:
    """
    Lightweight deterministic cross-signal reranker combining exact phrase match,
    title/content query-term coverage, authority, and quality score.
    """
    q_clean = (query or "").strip().lower()
    q_tokens = set(_TOKEN_RE.findall(q_clean))
    src = hit.get("_source", {})
    title = str(src.get("title") or "").lower()
    body = str(src.get("markdown") or src.get("content") or "").lower()

    base_score = float(hit.get("_score") or 0.0)
    if not q_tokens:
        return base_score

    title_tokens = set(_TOKEN_RE.findall(title))
    body_tokens = set(_TOKEN_RE.findall(body[:4000]))

    title_cov = len(q_tokens & title_tokens) / len(q_tokens)
    body_cov = len(q_tokens & body_tokens) / len(q_tokens)
    exact_phrase = 1.0 if q_clean and (q_clean in title or q_clean in body[:4000]) else 0.0
    authority = float(src.get("authority_score") or 0.0)
    quality = float(src.get("quality_score") or 0.5)

    return round(
        base_score
        + 0.45 * title_cov
        + 0.30 * body_cov
        + 0.35 * exact_phrase
        + 0.15 * authority
        + 0.10 * quality,
        6,
    )


def rerank_hits(
    query: str,
    hits: Sequence[Dict[str, Any]],
    scorer: Optional[Callable[[str, Dict[str, Any]], float]] = None,
) -> List[Dict[str, Any]]:
    """Rerank candidate hits with an optional custom cross-encoder scorer."""
    score_fn = scorer or _default_rerank_score
    scored: List[Dict[str, Any]] = []
    for hit in hits:
        updated = dict(hit)
        updated["_score"] = float(score_fn(query, hit))
        scored.append(updated)
    scored.sort(key=lambda item: item["_score"], reverse=True)
    return scored
