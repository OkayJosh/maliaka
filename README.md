# Web Search MVP – README

This repository contains the **Web Search MVP**, a Django-based search engine with a Kafka-powered ingestion pipeline, Elasticsearch search backend, and a Vite/React UI.
This README describes the system architecture, repository structure, conventions, APIs, ingestion pipelines, and operational guidelines.

---

## AGENTS Specification

**This file acts as the living architectural spec.**
Keep it in sync with the Mermaid diagrams in `docs/arch*.mmd` and the actual code paths.

---

## 1. Role & Scope

* This repo includes the full backend, ingestion workers, and frontend for a lightweight web-scale search engine.
* All changes must be **incremental**, **test-backed**, and **documented**.
* Only ship architectural modifications after updating this README and the diagrams.
* Align with the existing **Django + Celery + Kafka + Elasticsearch** stack; avoid unimplemented speculative designs.

---

## 2. Repository Structure

```
backend/               Django 5 project + Celery workers
  backend_project/     Settings, URLs, WSGI/ASGI, celery app
  search_service/      Domain, application, infrastructure, API, tasks
  Dockerfile
  manage.py
  requirements.txt

frontend/              Vite + React UI (search/results/recrawl console)

docs/                  Mermaid architecture diagrams (arch*.mmd, *.svg)

docker-compose*.yml    Local orchestration for db/redis/kafka/es/app

nginx/                 Edge proxy configuration for production
```

---

## 3. Technology Stack & Conventions

### Backend

* **Django 5**, **Django REST Framework**
* **Celery** for async tasks
* **Postgres** as primary DB
* **Redis** as Celery broker & results backend
* **Kafka (KRaft mode)** for ingestion pipelines
* **Elasticsearch 8** for document indexing/search

### Frontend

* **Vite + React**
* Uses `VITE_API_TOKEN` to authenticate
* Calls backend endpoints via `/api/v1/*`

### Authentication

* Bearer token scheme
* `API_AUTH_TOKEN` enforced by
  `search_service.interfaces.api.auth.BearerTokenAuthentication`

### Code Organization

* Follows **domain/application/infrastructure/interfaces** separation under `search_service/`
* Management commands define long-running ingestion workers
* Search index logic in `search_service/documents.py`
* All environment defaults consolidated in `backend_project/settings.py`

---

## 4. Query Path (Search Flow)

(Referenced in `docs/arch_scale_100B_40B.mmd`)

1. **Client → Cloudflare/Nginx**
2. **Nginx → Django SearchView** (`/api/v1/search`)
3. **Serializer validation** (`SearchQuerySerializer`)
4. **Elasticsearch query** via
   `search_service.infrastructure.search_client`
5. **Response shaping** with `build_search_response`

### Response shape

```json
{
  "query": "string",
  "page": 1,
  "page_size": 10,
  "total_results": 12345,
  "results": [
    {"url": "...", "title": "...", "snippet": "...", "score": 1.23}
  ],
  "timing_ms": 23
}
```

### Suggestions Route

* `/api/v1/suggest`
* Uses `get_search_suggestions` to query ES prefix analyzer.

---

## 5. Ingestion & Recrawl Pipeline

### Kafka Topics

(Target: 64 partitions each)

* `raw_fetch`
* `raw_fetched_pages`
* `parsed_pages`
* `enriched_documents`
* `index_requests`
* `recrawl_requests`
* `*-dlq` variants

Topics are configurable in Django settings.

### Storage

* Crawl frontier persisted in Postgres
  (`CrawlUrlModel`, `RecrawlJobModel`)
* Raw HTML stored via `FileSystemBlobStore`
  under `RAW_BLOB_STORE_PATH`

### Worker Processes (Management Commands)

| Worker                 | Purpose                                                    |
| ---------------------- | ---------------------------------------------------------- |
| `run_fetch_worker`     | Fetch URLs → store blob → emit `raw_fetched_pages`         |
| `run_parse_worker`     | Extract links/text → update frontier → emit `parsed_pages` |
| `run_enrich_worker`    | Normalize, dedupe, clean → emit `enriched_documents`       |
| `run_index_worker`     | Bulk index documents into Elasticsearch                    |
| `run_recrawl_worker`   | Consume recrawl events → publish URLs to `raw_fetch`       |
| `enqueue_due_recrawls` | Schedule recrawls based on deadlines/SLA                   |

### Celery Beat

* `discover_and_publish_documents` periodically seeds crawl frontier.

### Crawl Frontier Logic

`ingestion.frontier.DjangoCrawlFrontier`:

* Enforces domain-level politeness
* Respects `CRAWLER_*` domain caps
* Deduplicates URLs
* Coordinates scheduling

---

## 6. API Endpoints (`/api/v1/`)

| Method | Path                | Description                  |
| ------ | ------------------- | ---------------------------- |
| GET    | `/search`           | Search documents in ES       |
| GET    | `/suggest`          | Query suggestions            |
| POST   | `/recrawl`          | Create recrawl job & enqueue |
| GET    | `/recrawl/{job_id}` | Recrawl job status           |
| GET    | `/recrawl/jobs`     | List recent recrawl jobs     |
| POST   | `/crawl`            | Seed a new crawl URL         |
| GET    | `/crawl/jobs`       | List crawl jobs              |
| GET    | `/crawl/{job_id}`   | Crawl frontier introspection |

**Note:**
DRF viewsets & serializers are the source of truth; update this table after modifying endpoints.

---

## 7. Frontend Hooks

* Components live under `frontend/src/components/`:

  * `SearchPage`
  * `JobStatusPage`
  * `RecrawlConsolePage`
* API helper: `frontend/src/api.ts`

  * Injects bearer token
  * Automatically prepends `/api/v1`
* Styling: `frontend/src/styles.css`
  (Keep Vite defaults unless migrating to a design system)

---

## 8. Running Locally

### Standard development

```bash
docker compose up -d
```

Starts:

* Postgres
* Redis
* Kafka (KRaft)
* Elasticsearch
* Django app
* Celery workers & beat
* Frontend

### Production-ish stack

```bash
docker compose -f docker-compose.yml -f docker-compose-prod.yml up -d
```

Includes Nginx + Cloudflare Edge Tunnel.

### Without Docker

* Export environment variables from compose files
* Start Django:

  ```bash
  gunicorn backend_project.wsgi
  ```
* Start Celery:

  ```bash
  celery -A backend_project worker -l info
  celery -A backend_project beat -l info
  ```

---

## 9. Testing & Quality

### Backend Tests

```bash
python manage.py test search_service
```

* Uses SQLite by default unless `USE_SQLITE=0`
* Elasticsearch calls should be mocked

### Best Practices

* Add deterministic tests for:

  * Frontier logic
  * Kafka tasks
  * Serializers
  * API views
* Keep imports clean and typing consistent
* No enforced linting yet—avoid introducing tools without documenting them here.

---

## 10. Guardrails

* **Do NOT couple runtime code to MCP servers** or external research tools.
* Ingestion must remain **idempotent**, **fault-tolerant**, and **DLQ-aware**.
* API handlers must remain lightweight; avoid heavy computations in request cycle.
* Index/mapping changes must be **atomic** and documented before rollout.
* Never silently drop messages in ingestion.

---

## 11. Updating This README

Whenever architecture or code changes:

1. Update `docs/arch*.mmd` diagrams
2. Update topic names, endpoints, environment variables, or directory structure
3. Document new worker commands or ingestion behaviour
4. Keep descriptions accurate, concise, and actionable
