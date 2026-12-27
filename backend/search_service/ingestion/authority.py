from dataclasses import dataclass, field
import math
from typing import List, Sequence
from urllib.parse import urlsplit, urlunsplit

from search_service.infrastructure.models import PageLinkModel


@dataclass(frozen=True)
class LinkSignals:
    """Backlink and domain-authority signals computed from the crawl link graph."""

    backlinks: List[str] = field(default_factory=list)
    referring_domains: int = 0
    domain_referring_domains: int = 0
    authority_score: float = 0.0


def _canonical(url: str) -> str:
    cleaned = (url or "").strip()
    parsed = urlsplit(cleaned)
    if not parsed.scheme or not parsed.netloc:
        return cleaned
    return urlunsplit(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            parsed.path or "/",
            parsed.query,
            "",
        )
    )


def _domain(url: str) -> str:
    netloc = urlsplit(url).netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    return netloc


def record_outgoing_links(source_url: str, target_urls: Sequence[str]) -> int:
    """Persist deduplicated non-self link edges into PageLinkModel."""
    src = _canonical(source_url)
    src_domain = _domain(src)
    if not src or not src_domain or not target_urls:
        return 0

    edges: List[PageLinkModel] = []
    seen: set[str] = set()
    for raw_target in target_urls:
        tgt = _canonical(raw_target)
        if not tgt or tgt == src or tgt in seen:
            continue
        tgt_domain = _domain(tgt)
        if not tgt_domain:
            continue
        seen.add(tgt)
        edges.append(
            PageLinkModel(
                source_url=src[:1000],
                target_url=tgt[:1000],
                source_domain=src_domain[:255],
                target_domain=tgt_domain[:255],
            )
        )

    if not edges:
        return 0

    PageLinkModel.objects.bulk_create(edges, ignore_conflicts=True)
    return len(edges)


def compute_link_signals(url: str, max_backlinks: int = 50) -> LinkSignals:
    """
    Compute incoming backlinks and log-scaled domain authority from PageLinkModel.

    Weights unique external referring domains more heavily than raw link counts
    so intra-site or single-domain link spam cannot inflate authority.
    """
    target = _canonical(url)
    target_domain = _domain(target)
    if not target or not target_domain:
        return LinkSignals()

    page_qs = PageLinkModel.objects.filter(target_url=target)
    backlinks = list(
        page_qs.order_by("-discovered_at").values_list("source_url", flat=True)[
            :max_backlinks
        ]
    )
    referring_domains = (
        page_qs.exclude(source_domain=target_domain)
        .values("source_domain")
        .distinct()
        .count()
    )
    domain_referring_domains = (
        PageLinkModel.objects.filter(target_domain=target_domain)
        .exclude(source_domain=target_domain)
        .values("source_domain")
        .distinct()
        .count()
    )

    # Bounded [0.0, 1.0] authority score saturating smoothly around ~50 unique referring domains.
    raw_score = (
        0.65 * math.log1p(referring_domains)
        + 0.35 * math.log1p(domain_referring_domains)
    ) / math.log1p(50)
    authority_score = round(min(1.0, max(0.0, raw_score)), 4)

    return LinkSignals(
        backlinks=backlinks,
        referring_domains=referring_domains,
        domain_referring_domains=domain_referring_domains,
        authority_score=authority_score,
    )
