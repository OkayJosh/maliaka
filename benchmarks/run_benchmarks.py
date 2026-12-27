#!/usr/bin/env python3
"""
Reproducible local ingestion & retrieval benchmark suite for Malaika.

Measures real single-process throughput, p50/p95 latency, context-packing
latency, and Recall@10 / MRR@10 across BM25-like lexical scoring vs. Hybrid
(BM25 + dense vector kNN via RRF) vs. Hybrid + Reranking.

Usage:
    .venv/bin/python benchmarks/run_benchmarks.py --iterations 200 --json
"""

import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path
import platform
import re
import sys
import time
from typing import Any, Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend_project.settings")
os.environ.setdefault("USE_SQLITE", "1")
import django

django.setup()

from search_service.application.services import build_context_response
from search_service.infrastructure.hybrid_ranking import (
    reciprocal_rank_fusion,
    rerank_hits,
)
from search_service.ingestion.chunker import chunk_markdown
from search_service.ingestion.content_extractor import extract_content
from search_service.ingestion.embeddings import HashEmbeddingProvider
from search_service.ingestion.quality import compute_simhash, score_content_quality

_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")

SAMPLE_HTML = """
<html lang="en">
  <head>
    <title>Malaika Sovereign Web Index Architecture</title>
    <link rel="canonical" href="https://docs.malaika.dev/architecture/ingestion" />
    <meta name="author" content="Malaika Core Team" />
    <meta property="article:published_time" content="2026-12-20T09:00:00Z" />
  </head>
  <body>
    <nav><a href="/">Home</a><a href="/pricing">Pricing</a></nav>
    <div class="cookie-banner">Accept cookies</div>
    <main>
      <h1>Sovereign Web Index Architecture</h1>
      <p>Malaika pairs a polite PostgreSQL crawl frontier with Kafka stages,
      content-addressed raw HTML blobs, and Elasticsearch 8 hybrid retrieval.</p>
      <h2>Ingestion Pipeline</h2>
      <p>Fetch workers enforce robots.txt crawl-delay, send conditional GET
      headers (If-None-Match and If-Modified-Since), and store raw HTML once.</p>
      <pre><code class="language-python">def canonical_id(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()</code></pre>
      <table>
        <tr><th>Stage</th><th>Output</th></tr>
        <tr><td>Parse</td><td>Clean Markdown + metadata</td></tr>
        <tr><td>Enrich</td><td>Chunks, SimHash, embeddings, authority</td></tr>
      </table>
      <h2>Hybrid Retrieval</h2>
      <p>Reciprocal Rank Fusion merges lexical BM25 scores with cosine dense
      vector similarity so exact identifiers and conceptual queries both rank high.</p>
    </main>
    <footer>Copyright 2026 Malaika</footer>
  </body>
</html>
"""

EVAL_CORPUS: List[Dict[str, Any]] = [
    {
        "id": "doc-rrf",
        "url": "https://docs.malaika.dev/hybrid-search",
        "title": "Hybrid BM25 and Vector Search with Reciprocal Rank Fusion",
        "content": (
            "Combine Elasticsearch BM25 lexical scores with kNN cosine dense vector "
            "similarity using Reciprocal Rank Fusion (RRF) and optional reranking for "
            "grounded AI agent retrieval."
        ),
        "authority_score": 0.85,
        "quality_score": 0.95,
    },
    {
        "id": "doc-robots",
        "url": "https://docs.malaika.dev/politeness-robots",
        "title": "Crawl Frontier Politeness, Robots.txt, and Conditional GETs",
        "content": (
            "Enforce robots.txt disallow rules and Crawl-delay directives per domain. "
            "Send If-None-Match ETag and If-Modified-Since headers so HTTP 304 responses "
            "avoid redundant parsing and bandwidth waste on recrawls."
        ),
        "authority_score": 0.78,
        "quality_score": 0.92,
    },
    {
        "id": "doc-blobs",
        "url": "https://docs.malaika.dev/blob-storage",
        "title": "Content-Addressed Raw HTML Blob Storage for S3 and MinIO",
        "content": (
            "Persist fetched HTML payloads by SHA-256 content hash in S3 or MinIO "
            "and send lightweight blob_key references through Kafka topics so multi-pod "
            "parse workers replay HTML without refetching origin servers."
        ),
        "authority_score": 0.72,
        "quality_score": 0.90,
    },
    {
        "id": "doc-chunks",
        "url": "https://docs.malaika.dev/markdown-chunking",
        "title": "Heading-Aware Markdown Passage Chunking for Citations",
        "content": (
            "Strip navigation boilerplate from HTML into clean Markdown tables, lists, "
            "and fenced code blocks. Split sections into 300-600 token chunks with exact "
            "character offsets and heading breadcrumbs for verifiable LLM citations."
        ),
        "authority_score": 0.80,
        "quality_score": 0.94,
    },
    {
        "id": "doc-sla",
        "url": "https://docs.malaika.dev/recrawl-sla",
        "title": "Freshness SLAs, Deadlines, and Priority Recrawl Scheduling",
        "content": (
            "Track recrawl job deadlines, measure p50 and p95 staleness, detect expired "
            "jobs, and guarantee fresh domain-scoped web indices for latency-sensitive "
            "AI applications and RAG pipelines."
        ),
        "authority_score": 0.76,
        "quality_score": 0.91,
    },
    {
        "id": "doc-dlq",
        "url": "https://docs.malaika.dev/dlq-reliability",
        "title": "Dead-Letter Queues for Elasticsearch Bulk Indexing Failures",
        "content": (
            "Inspect per-item Elasticsearch bulk errors and transport failures inside "
            "BulkIndexWorker and route failed actions with error context to index_requests-dlq "
            "so zero documents are silently dropped."
        ),
        "authority_score": 0.74,
        "quality_score": 0.90,
    },
    {
        "id": "doc-keda",
        "url": "https://docs.malaika.dev/keda-autoscaling",
        "title": "Kubernetes KEDA Autoscaling on Kafka Consumer Group Lag",
        "content": (
            "Attach KEDA ScaledObjects to fetch, parse, enrich, and index worker "
            "Deployments so Kubernetes scales pods automatically when Kafka consumer "
            "group lag exceeds configured thresholds."
        ),
        "authority_score": 0.70,
        "quality_score": 0.89,
    },
    {
        "id": "doc-collections",
        "url": "https://docs.malaika.dev/multi-tenant-collections",
        "title": "Multi-Tenant Collections and Scoped API Keys",
        "content": (
            "Host isolated vertical search collections with separate Elasticsearch index "
            "aliases, domain allowlists, refresh SLAs, retention policies, and SHA-256 "
            "hashed collection-scoped bearer API keys."
        ),
        "authority_score": 0.82,
        "quality_score": 0.93,
    },
    {
        "id": "doc-alias",
        "url": "https://docs.malaika.dev/zero-downtime-aliases",
        "title": "Zero-Downtime Elasticsearch Reindexing with Versioned Aliases",
        "content": (
            "Provision multi-shard, replicated indices from composable index templates "
            "and swap aliases atomically via update_aliases so schema migrations cause "
            "zero search downtime."
        ),
        "authority_score": 0.75,
        "quality_score": 0.92,
    },
    {
        "id": "doc-mcp",
        "url": "https://docs.malaika.dev/mcp-agent-integration",
        "title": "Standalone MCP Server and Open WebUI RAG Integration",
        "content": (
            "Expose search, get_context, crawl_url, recrawl_url, and push_document via "
            "a decoupled stdio MCP server plus drop-in LangChain, LlamaIndex, and Open "
            "WebUI adapters calling Malaika REST APIs."
        ),
        "authority_score": 0.79,
        "quality_score": 0.91,
    },
]

EVAL_QUERIES: List[Tuple[str, str]] = [
    ("combine bm25 lexical and knn cosine vector with rrf", "doc-rrf"),
    ("robots crawl-delay etag 304 conditional get", "doc-robots"),
    ("sha-256 s3 minio blob_key kafka raw html", "doc-blobs"),
    ("markdown chunks character offsets heading breadcrumbs citations", "doc-chunks"),
    ("recrawl deadline p95 staleness freshness sla", "doc-sla"),
    ("bulk index per-item errors dead-letter queue dlq", "doc-dlq"),
    ("keda scaledobject kafka consumer lag autoscaling", "doc-keda"),
    ("isolated vertical collections scoped bearer api keys", "doc-collections"),
    ("atomic update_aliases zero downtime reindex shards replicas", "doc-alias"),
    ("mcp server langchain llamaindex open webui adapter", "doc-mcp"),
]


def _percentile(values: List[float], pct: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    idx = (len(ordered) - 1) * pct
    low = int(idx)
    high = min(len(ordered) - 1, low + 1)
    frac = idx - low
    return ordered[low] * (1.0 - frac) + ordered[high] * frac


def _cosine(a: List[float], b: List[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def _bm25_rank(query: str, corpus: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    q_tokens = _TOKEN_RE.findall(query.lower())
    n_docs = len(corpus)
    doc_tokens = [
        _TOKEN_RE.findall(f"{d['title']} {d['content']}".lower()) for d in corpus
    ]
    avgdl = sum(len(t) for t in doc_tokens) / max(1, n_docs)
    df: Counter = Counter()
    for toks in doc_tokens:
        for tok in set(toks):
            df[tok] += 1

    scored = []
    for doc, toks in zip(corpus, doc_tokens):
        tf = Counter(toks)
        dl = len(toks)
        score = 0.0
        for qt in q_tokens:
            if tf[qt] == 0:
                continue
            idf = math.log((n_docs - df[qt] + 0.5) / (df[qt] + 0.5) + 1.0)
            score += idf * (tf[qt] * 2.5) / (tf[qt] + 1.5 * (0.25 + 0.75 * dl / avgdl))
        scored.append(
            {
                "_id": doc["id"],
                "_score": round(score, 6),
                "_source": doc,
            }
        )
    scored.sort(key=lambda h: h["_score"], reverse=True)
    return scored


def run_benchmark(iterations: int = 200) -> Dict[str, Any]:
    # 1. HTML -> Markdown extraction benchmark
    extract_latencies_ms: List[float] = []
    t0 = time.perf_counter()
    extracted = None
    for _ in range(iterations):
        s = time.perf_counter()
        extracted = extract_content(
            SAMPLE_HTML, "https://docs.malaika.dev/architecture/ingestion"
        )
        extract_latencies_ms.append((time.perf_counter() - s) * 1000.0)
    extract_total_s = time.perf_counter() - t0
    assert extracted is not None

    # 2. Enrichment stage (chunking + SimHash + quality + embedding) benchmark
    embedder = HashEmbeddingProvider(dimensions=384)
    enrich_latencies_ms: List[float] = []
    t0 = time.perf_counter()
    for _ in range(iterations):
        s = time.perf_counter()
        chunk_markdown(extracted.markdown)
        compute_simhash(extracted.text)
        score_content_quality(extracted.text, extracted.markdown, extracted.title)
        embedder.embed(f"{extracted.title}\n\n{extracted.text}")
        enrich_latencies_ms.append((time.perf_counter() - s) * 1000.0)
    enrich_total_s = time.perf_counter() - t0

    # 3. Hybrid retrieval Recall@10, MRR@10, and latency benchmark
    doc_vectors = {
        doc["id"]: embedder.embed(f"{doc['title']} {doc['content']}")
        for doc in EVAL_CORPUS
    }
    retrieval_latencies_ms: List[float] = []
    context_latencies_ms: List[float] = []

    metrics_by_mode: Dict[str, Dict[str, float]] = {
        "bm25": {"hits_at_10": 0.0, "mrr": 0.0},
        "hybrid_rrf": {"hits_at_10": 0.0, "mrr": 0.0},
        "hybrid_rerank": {"hits_at_10": 0.0, "mrr": 0.0},
    }

    for query, expected_id in EVAL_QUERIES:
        s = time.perf_counter()
        bm25_hits = _bm25_rank(query, EVAL_CORPUS)
        q_vec = embedder.embed(query)
        knn_hits = sorted(
            [
                {
                    "_id": doc["id"],
                    "_score": round(_cosine(q_vec, doc_vectors[doc["id"]]), 6),
                    "_source": doc,
                }
                for doc in EVAL_CORPUS
            ],
            key=lambda h: h["_score"],
            reverse=True,
        )
        fused = reciprocal_rank_fusion([bm25_hits, knn_hits], k=60)
        reranked = rerank_hits(query, fused)
        retrieval_latencies_ms.append((time.perf_counter() - s) * 1000.0)

        cs = time.perf_counter()
        ctx = build_context_response(
            query,
            {"hits": {"total": {"value": len(reranked)}, "hits": reranked[:5]}},
            max_tokens=300,
            timing_ms={"total": 1},
        )
        assert ctx.total_tokens <= 300
        context_latencies_ms.append((time.perf_counter() - cs) * 1000.0)

        for mode_name, ranked in (
            ("bm25", bm25_hits),
            ("hybrid_rrf", fused),
            ("hybrid_rerank", reranked),
        ):
            top10 = [h["_id"] for h in ranked[:10]]
            if expected_id in top10:
                metrics_by_mode[mode_name]["hits_at_10"] += 1.0
                rank_pos = top10.index(expected_id) + 1
                metrics_by_mode[mode_name]["mrr"] += 1.0 / rank_pos

    q_count = len(EVAL_QUERIES)
    retrieval_quality = {
        mode: {
            "recall_at_10": round(vals["hits_at_10"] / q_count, 4),
            "mrr_at_10": round(vals["mrr"] / q_count, 4),
        }
        for mode, vals in metrics_by_mode.items()
    }

    return {
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "cpu_count": os.cpu_count(),
            "iterations": iterations,
        },
        "extraction_stage": {
            "pages_per_sec": round(iterations / max(extract_total_s, 1e-6), 1),
            "p50_ms": round(_percentile(extract_latencies_ms, 0.50), 3),
            "p95_ms": round(_percentile(extract_latencies_ms, 0.95), 3),
        },
        "enrichment_stage": {
            "docs_per_sec": round(iterations / max(enrich_total_s, 1e-6), 1),
            "p50_ms": round(_percentile(enrich_latencies_ms, 0.50), 3),
            "p95_ms": round(_percentile(enrich_latencies_ms, 0.95), 3),
        },
        "hybrid_retrieval": {
            "p50_ms": round(_percentile(retrieval_latencies_ms, 0.50), 3),
            "p95_ms": round(_percentile(retrieval_latencies_ms, 0.95), 3),
            "context_pack_p95_ms": round(_percentile(context_latencies_ms, 0.95), 3),
            "quality": retrieval_quality,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Malaika ingestion & retrieval benchmarks.")
    parser.add_argument("--iterations", type=int, default=200)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    results = run_benchmark(iterations=args.iterations)
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
