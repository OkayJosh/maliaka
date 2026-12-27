# Malaika Benchmarks & Scalability Architecture

This document separates **measured single-process benchmarks** run directly against the current repository from the **target multi-node horizontal scale architecture**.

---

## 1. Measured Local Single-Process Benchmarks

Reproduce locally with:

```bash
.venv/bin/python benchmarks/run_benchmarks.py --iterations 250 --json
```

**Environment:** Python `3.13.10` · Linux x86_64 (8 vCPU) · `250` iterations · single Python process (no horizontal parallelism).

| Stage / Metric | Measured Throughput | p50 Latency | p95 Latency | Notes |
| --- | --- | --- | --- | --- |
| **HTML → Markdown Extraction** (`content_extractor.py`) | **306.5 pages/sec** | `2.957 ms` | `4.669 ms` | Boilerplate strip, GFM tables, fenced code blocks, canonical/author/date metadata |
| **Enrichment Stage** (`chunker` + `SimHash` + `quality` + 384-d `HashEmbeddingProvider`) | **372.0 docs/sec** | `2.338 ms` | `4.129 ms` | Heading-aware chunks with offsets, 64-bit SimHash, spam scoring, 384-d cosine vector |
| **Hybrid Retrieval** (BM25 + kNN + RRF + Rerank, in-memory eval corpus) | — | `1.362 ms` | `1.439 ms` | Excludes Elasticsearch network I/O |
| **Context Packing** (`build_context_response`, `max_tokens=300`) | — | — | `0.292 ms` | Strict token-budget enforcement with provenance metadata |

### Retrieval Quality (Labeled Eval Corpus — `benchmarks/run_benchmarks.py`)

| Retrieval Mode | Recall@10 | MRR@10 |
| --- | --- | --- |
| BM25 (Lexical) | `1.0000` | `1.0000` |
| Hybrid (BM25 + Vector kNN via RRF) | `1.0000` | `1.0000` |
| Hybrid RRF + Rerank | `1.0000` | `1.0000` |

> **Note:** End-to-end production throughput is bounded by origin HTTP fetch latency, Kafka partition count (`KAFKA_TARGET_PARTITIONS=64`), Elasticsearch bulk refresh interval (`ES_REFRESH_INTERVAL=5s`), and KEDA worker replica count (`charts/web-search/templates/keda-scaledobjects.yaml`).

---

## 2. Production Defaults & Horizontal Scaling Architecture

### Hardened Cluster Defaults (`charts/web-search/values.yaml`)
- **Elasticsearch:** Versioned indices (`<alias>-v000001`) managed via `manage_es_index` with composable index templates (`ES_NUMBER_OF_SHARDS=3`, `ES_NUMBER_OF_REPLICAS=1`, `ES_REFRESH_INTERVAL=5s`) and atomic zero-downtime `update_aliases` swaps.
- **Autoscaling (KEDA):** Kafka consumer-group lag `ScaledObject`s on `fetch` (1–32), `parse` (1–24), `enrich` (1–16), `index` (1–16), and `recrawl` (1–8).
- **Observability:** Prometheus exposition at `GET /metrics` (`malaika_http_requests_total`, `malaika_http_request_duration_seconds`, `malaika_pipeline_messages_total`, `malaika_pipeline_dlq_total`), health check at `GET /healthz`, and opt-in OpenTelemetry tracing (`OTEL_ENABLED=1`).

### Target Multi-Node Architecture Reference

| Component | Horizontal Scaling Mechanism |
| --- | --- |
| **API Plane** (Django/DRF) | Stateless pods behind Nginx/Cloudflare edge caching; scoped multi-tenant collections isolate vertical indices |
| **Kafka Backbone** | Partitioned topics (`64` partitions target) with dedicated `-dlq` topics per stage |
| **Fetch Tier** | Async `httpx` pods with per-domain `robots.txt` politeness, conditional GETs (`304`), optional Playwright SPA escalation, and S3/MinIO blob store (`RAW_BLOB_STORE_BACKEND=s3`) |
| **Parse / Enrich / Index Tiers** | Independently KEDA-autoscaled worker pools keyed on Kafka consumer-group lag |
| **Frontier & Link Graph** | PostgreSQL (`CrawlUrlModel`, `RecrawlJobModel`, `PageLinkModel`, `CollectionModel`) with `SELECT ... FOR UPDATE SKIP LOCKED` round-robin domain scheduling |
