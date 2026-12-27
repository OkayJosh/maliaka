from datetime import datetime, timedelta
import hashlib
from urllib.parse import urlsplit

from django.utils import timezone
from django.conf import settings
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, OpenApiExample, OpenApiTypes

from search_service.application.services import (
    build_context_response,
    build_search_response,
)
from search_service.ingestion.content_extractor import extract_content
from search_service.ingestion.frontier import DjangoCrawlFrontier, FrontierConfig
from search_service.ingestion.publishers import KafkaJSONPublisher
from search_service.infrastructure.models import CrawlUrlModel, RecrawlJobModel
from search_service.infrastructure.repositories import create_recrawl_job
from search_service.infrastructure.search_client import (
    SearchFilters,
    search_documents,
    get_search_suggestions,
)
from search_service.interfaces.api.serializers import (
    ContextQuerySerializer,
    ContextResponseSerializer,
    PushDocumentSerializer,
    PushIndexRequestSerializer,
    SearchQuerySerializer,
    SuggestionQuerySerializer,
    RecrawlRequestSerializer,
    RecrawlJobSerializer,
    CrawlRequestSerializer,
    CrawlJobSerializer,
    CrawlJobListResponseSerializer,
    RecrawlJobListResponseSerializer,
    SuggestionResponseSerializer,
    SearchResponseSerializer,
)
from search_service.interfaces.tasks.crawler import RecrawlService


def publish_parsed_pages(payloads: list[dict]) -> int:
    """Publish pushed/webhook documents straight to the parsed_pages Kafka topic."""
    if not payloads:
        return 0
    publisher = KafkaJSONPublisher(
        bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
        topic=settings.PARSED_PAGE_TOPIC,
        dlq_topic=settings.PARSED_PAGE_DLQ_TOPIC,
        client_id=settings.KAFKA_CLIENT_ID,
    )
    try:
        for payload in payloads:
            publisher.publish(payload)
    finally:
        publisher.close()
    return len(payloads)


@extend_schema(
    summary="Full-text search across indexed documents.",
    description="Search for documents indexed in the search service using a query string (q). Supports pagination with page and page_size. Returns the query, page details, result count, search result list and timing.",
    request=SearchQuerySerializer,
    responses={
        200: SearchResponseSerializer,
        400: OpenApiTypes.OBJECT,
        401: OpenApiTypes.OBJECT,
        403: OpenApiTypes.OBJECT,
        404: OpenApiTypes.OBJECT,
        500: OpenApiTypes.OBJECT,
    },
    examples=[
        OpenApiExample(
            "Search Request",
            description="A sample search query for 'openai' with 1st page and 10 results per page.",
            value={"q": "openai", "page": 1, "page_size": 10},
            request_only=True,
        ),
        OpenApiExample(
            "Search Success Response",
            description="A paginated, successful search response.",
            value={
                "query": "openai",
                "page": 1,
                "page_size": 10,
                "total_results": 1234,
                "results": [
                    {
                        "title": "OpenAI launches GPT-4",
                        "url": "https://openai.com/news/gpt-4",
                        "snippet": "OpenAI announced...",
                    }
                ],
                "timing_ms": {"total": 45},
            },
            response_only=True,
        ),
        OpenApiExample(
            "Bad Request",
            description="Returned if a required query param is missing.",
            value={"detail": "q is required."},
            status_codes=["400"],
        ),
    ],
    tags=["Search"],
)
class SearchView(APIView):
    def get(self, request):
        serializer = SearchQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        q = serializer.validated_data["q"]
        page = serializer.validated_data["page"]
        page_size = serializer.validated_data["page_size"]
        mode = serializer.validated_data["mode"]
        rerank = serializer.validated_data["rerank"]
        filters = SearchFilters(**serializer.get_normalized_filters())

        if filters.is_empty() and mode == "bm25" and not rerank:
            es_response, timing = search_documents(q, page, page_size)
        else:
            es_response, timing = search_documents(
                q,
                page,
                page_size,
                filters=filters,
                mode=mode,
                rerank=rerank,
            )
        dto = build_search_response(
            q, page, page_size, es_response, {"total": timing["total"]}
        )
        response = SearchResponseSerializer(
            data={
                "query": dto.query,
                "page": dto.page,
                "page_size": dto.page_size,
                "total_results": dto.total_results,
                "results": [r.__dict__ for r in dto.results],
                "timing_ms": dto.timing_ms,
            }
        )
        response.is_valid(raise_exception=False)
        return Response(response.data)


@extend_schema(
    summary="Retrieve token-budgeted cited Markdown context passages for AI agents.",
    description=(
        "Runs hybrid (BM25 + vector kNN via RRF) or lexical retrieval with optional "
        "domain/language/freshness filters and packs the highest-ranked Markdown "
        "passages into the requested max_tokens budget with provenance metadata."
    ),
    request=ContextQuerySerializer,
    responses={200: ContextResponseSerializer, 400: OpenApiTypes.OBJECT},
    tags=["Search"],
)
class ContextView(APIView):
    def get(self, request):
        serializer = ContextQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        q = serializer.validated_data["q"]
        max_tokens = serializer.validated_data["max_tokens"]
        limit = serializer.validated_data["limit"]
        mode = serializer.validated_data["mode"]
        rerank = serializer.validated_data["rerank"]
        filters = SearchFilters(**serializer.get_normalized_filters())

        es_response, timing = search_documents(
            q,
            page=1,
            page_size=limit,
            filters=filters,
            mode=mode,
            rerank=rerank,
        )
        dto = build_context_response(
            q, es_response, max_tokens=max_tokens, timing_ms={"total": timing["total"]}
        )
        response = ContextResponseSerializer(
            data={
                "query": dto.query,
                "max_tokens": dto.max_tokens,
                "total_tokens": dto.total_tokens,
                "passages": [p.__dict__ for p in dto.passages],
                "timing_ms": dto.timing_ms,
            }
        )
        response.is_valid(raise_exception=False)
        return Response(response.data)


@extend_schema(
    summary="Push or webhook-ingest documents directly into the indexing pipeline.",
    description=(
        "Accepts either a single document object or a batch (`documents: [...]`) "
        "containing Markdown, plain content, or raw HTML, and emits ParsedPage "
        "events directly to Kafka without waiting for crawler discovery."
    ),
    request=PushIndexRequestSerializer,
    responses={202: OpenApiTypes.OBJECT, 400: OpenApiTypes.OBJECT},
    tags=["Ingestion"],
)
class PushIndexView(APIView):
    def post(self, request):
        raw_data = request.data
        if isinstance(raw_data, dict) and "documents" in raw_data:
            batch_serializer = PushIndexRequestSerializer(data=raw_data)
            batch_serializer.is_valid(raise_exception=True)
            docs = batch_serializer.validated_data["documents"]
        else:
            single_serializer = PushDocumentSerializer(data=raw_data)
            single_serializer.is_valid(raise_exception=True)
            docs = [single_serializer.validated_data]

        now_iso = datetime.utcnow().isoformat()
        payloads = []
        accepted = []

        for item in docs:
            url = item["url"]
            raw_html = (item.get("html") or "").strip()
            markdown = (item.get("markdown") or "").strip()
            text = (item.get("content") or "").strip()
            title = (item.get("title") or "").strip()
            language = (item.get("language") or "en").strip().lower()
            author = item.get("author")
            published_at = item.get("published_at")
            modified_at = item.get("modified_at")
            canonical_url = url
            domain = urlsplit(url).netloc.lower().removeprefix("www.")

            if raw_html and not markdown:
                extracted = extract_content(raw_html, url)
                markdown = extracted.markdown
                text = text or extracted.text
                title = title or extracted.title
                language = language or extracted.language
                canonical_url = extracted.canonical_url
                domain = extracted.domain
                author = author or extracted.author
                published_at = published_at or extracted.published_at
                modified_at = modified_at or extracted.modified_at
            else:
                if not markdown:
                    markdown = text
                if not text:
                    text = markdown
                if not title:
                    title = url

            content_hash = hashlib.sha256(
                (markdown or text).encode("utf-8")
            ).hexdigest()
            source_type = item.get("source_type") or "push"

            payloads.append(
                {
                    "url": url,
                    "title": title[:500],
                    "text": text,
                    "markdown": markdown,
                    "language": language,
                    "links": item.get("links") or [],
                    "content_hash": content_hash,
                    "fetched_at": now_iso,
                    "depth": 0,
                    "canonical_url": canonical_url,
                    "domain": domain,
                    "author": author,
                    "published_at": published_at,
                    "modified_at": modified_at,
                    "source_type": source_type,
                }
            )
            accepted.append(
                {
                    "url": url,
                    "content_hash": content_hash,
                    "source_type": source_type,
                }
            )

        publish_parsed_pages(payloads)
        return Response(
            {"accepted": len(accepted), "documents": accepted},
            status=status.HTTP_202_ACCEPTED,
        )


@extend_schema(
    summary="Get search query autocomplete suggestions.",
    description="Fetch typeahead/instant suggestions for a given query prefix (q). Specify limit for maximum number of suggestions.",
    request=SuggestionQuerySerializer,
    responses={
        200: SuggestionResponseSerializer,
        400: OpenApiTypes.OBJECT,
        401: OpenApiTypes.OBJECT,
        403: OpenApiTypes.OBJECT,
        404: OpenApiTypes.OBJECT,
        500: OpenApiTypes.OBJECT,
    },
    examples=[
        OpenApiExample(
            "Suggestion Request",
            description="A sample suggestion query for prefix 'pyth' with up to 5 suggestions.",
            value={"q": "pyth", "limit": 5},
            request_only=True,
        ),
        OpenApiExample(
            "Suggestion Success Response",
            description="A successful suggestion response.",
            value={
                "query": "pyth",
                "suggestions": ["python", "python tutorial", "python list"],
            },
            response_only=True,
        ),
    ],
    tags=["Search"],
)
class SuggestionView(APIView):
    def get(self, request):
        serializer = SuggestionQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        query = serializer.validated_data["q"]
        limit = serializer.validated_data["limit"]

        suggestions = get_search_suggestions(query, limit)
        response = SuggestionResponseSerializer(
            data={"query": query, "suggestions": suggestions}
        )
        response.is_valid(raise_exception=False)
        return Response(response.data)


@extend_schema(
    summary="Request a recrawl for a specific URL.",
    description="Submits a recrawl job for the given URL. The job is queued and processed asynchronously.",
    request=RecrawlRequestSerializer,
    responses={
        202: RecrawlJobSerializer,
        400: OpenApiTypes.OBJECT,
        401: OpenApiTypes.OBJECT,
        403: OpenApiTypes.OBJECT,
        404: OpenApiTypes.OBJECT,
        500: OpenApiTypes.OBJECT,
    },
    examples=[
        OpenApiExample(
            "Recrawl Request",
            description="A valid recrawl request for a URL.",
            value={"url": "https://openai.com"},
            request_only=True,
        ),
        OpenApiExample(
            "Recrawl Accepted",
            description="Job successfully submitted and started.",
            value={
                "job_id": "ec8f...",
                "url": "https://openai.com",
                "status": "pending",
            },
            response_only=True,
            status_codes=["202"],
        ),
        OpenApiExample(
            "Invalid Input",
            description="Returned if URL is invalid.",
            value={"url": ["Enter a valid URL."]},
            status_codes=["400"],
        ),
    ],
    tags=["Recrawl"],
)
class RecrawlRequestView(APIView):
    def post(self, request):
        serializer = RecrawlRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        url = serializer.validated_data["url"]
        now = timezone.now()
        job = create_recrawl_job(
            url=url,
            due_at=now,
            deadline=now + timedelta(seconds=settings.RECRAWL_SLA_SECONDS),
            priority=10,
        )
        RecrawlService.recrawl_task.delay(str(job.id), url)
        response = RecrawlJobSerializer(job)
        return Response(response.data, status=status.HTTP_202_ACCEPTED)


@extend_schema(
    summary="Check status of a recrawl job.",
    description="Fetches the status and details for a single recrawl job, identified by job_id.",
    request=None,
    parameters=[
        {
            "name": "job_id",
            "required": True,
            "in": "path",
            "description": "Unique Job ID.",
            "type": "string",
        }
    ],
    responses={
        200: RecrawlJobSerializer,
        400: OpenApiTypes.OBJECT,
        401: OpenApiTypes.OBJECT,
        403: OpenApiTypes.OBJECT,
        404: OpenApiTypes.OBJECT,
        500: OpenApiTypes.OBJECT,
    },
    examples=[
        OpenApiExample(
            "Recrawl Job Status",
            description="Sample recrawl job status.",
            value={
                "id": "ec8f...",
                "url": "https://openai.com",
                "status": "completed",
                "created_at": "2023-10-14T09:56:21Z",
                "started_at": "2023-10-14T09:56:22Z",
                "completed_at": "2023-10-14T09:56:23Z",
                "error_message": None,
            },
            response_only=True,
        ),
        OpenApiExample(
            "Not Found",
            description="Returned if provided job_id does not exist.",
            value={"detail": "Not found."},
            status_codes=["404"],
        ),
    ],
    tags=["Recrawl"],
)
class JobStatusView(APIView):
    def get(self, request, job_id: str):
        job = get_object_or_404(RecrawlJobModel, pk=job_id)
        serializer = RecrawlJobSerializer(job)
        return Response(serializer.data)


@extend_schema(
    summary="List recent recrawl jobs.",
    description="Returns a limited list of most recent recrawl jobs. Use the 'limit' query parameter to control the result count.",
    parameters=[
        {
            "name": "limit",
            "required": False,
            "in": "query",
            "description": "Max results (default 50)",
            "type": "integer",
        }
    ],
    responses={
        200: RecrawlJobListResponseSerializer,
        400: OpenApiTypes.OBJECT,
        401: OpenApiTypes.OBJECT,
        403: OpenApiTypes.OBJECT,
        404: OpenApiTypes.OBJECT,
        500: OpenApiTypes.OBJECT,
    },
    examples=[
        OpenApiExample(
            "Recrawl Job List",
            description="Multiple recrawl jobs listed by most recent.",
            value={
                "results": [
                    {
                        "id": "ec8f...",
                        "url": "https://site.com",
                        "status": "pending",
                        "created_at": "...",
                        "started_at": None,
                        "completed_at": None,
                        "error_message": None,
                    }
                ]
            },
            response_only=True,
        )
    ],
    tags=["Recrawl"],
)
class RecrawlJobListView(APIView):
    def get(self, request):
        limit = int(request.query_params.get("limit", 50) or 50)
        queryset = RecrawlJobModel.objects.order_by("-created_at")[:limit]
        serializer = RecrawlJobSerializer(queryset, many=True)
        response = RecrawlJobListResponseSerializer(data={"results": serializer.data})
        response.is_valid(raise_exception=False)
        return Response(response.data, status=status.HTTP_200_OK)


@extend_schema(
    summary="Request a new crawl for a URL.",
    description="Submits a new crawl job for the specified URL to the crawling queue. Returns async crawl job tracking info.",
    request=CrawlRequestSerializer,
    responses={
        202: CrawlJobSerializer,
        400: OpenApiTypes.OBJECT,
        401: OpenApiTypes.OBJECT,
        403: OpenApiTypes.OBJECT,
        404: OpenApiTypes.OBJECT,
        500: OpenApiTypes.OBJECT,
    },
    examples=[
        OpenApiExample(
            "Crawl Request",
            description="Request to crawl a site URL.",
            value={"url": "https://python.org"},
            request_only=True,
        ),
        OpenApiExample(
            "Crawl Job Accepted",
            description="Crawl job was queued and returns tracking info.",
            value={
                "id": "c1b2...",
                "url": "https://python.org",
                "depth": 0,
                "status": "pending",
                "last_discovered_at": None,
                "last_crawled_at": None,
                "error_message": None,
                "created_at": "2023-10-14T10:02:00Z",
                "updated_at": "2023-10-14T10:02:00Z",
            },
            response_only=True,
            status_codes=["202"],
        ),
    ],
    tags=["Crawl"],
)
class CrawlRequestView(APIView):
    frontier = DjangoCrawlFrontier(
        FrontierConfig(
            same_domain_only=settings.CRAWLER_SAME_DOMAIN_ONLY,
            max_pages_per_domain=getattr(
                settings, "CRAWLER_MAX_PAGES_PER_DOMAIN", None
            ),
        )
    )

    def post(self, request):
        serializer = CrawlRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        url = serializer.validated_data["url"]

        self.frontier.ensure_seed_urls([url])
        job = CrawlUrlModel.objects.get(url=url)
        response = CrawlJobSerializer(job)
        return Response(response.data, status=status.HTTP_202_ACCEPTED)


@extend_schema(
    summary="List recent crawl jobs.",
    description="Returns a limited list of the most recently updated crawl jobs. Use the 'limit' query param for max results (default 100).",
    parameters=[
        {
            "name": "limit",
            "required": False,
            "in": "query",
            "description": "Max results (default 100)",
            "type": "integer",
        }
    ],
    responses={
        200: CrawlJobListResponseSerializer,
        400: OpenApiTypes.OBJECT,
        401: OpenApiTypes.OBJECT,
        403: OpenApiTypes.OBJECT,
        404: OpenApiTypes.OBJECT,
        500: OpenApiTypes.OBJECT,
    },
    examples=[
        OpenApiExample(
            "Crawl Job List",
            description="Sample crawl jobs listed (truncated).",
            value={
                "results": [
                    {
                        "id": "c1b2...",
                        "url": "https://site.com",
                        "depth": 0,
                        "status": "completed",
                        "last_discovered_at": "2023-10-14T10:12:00Z",
                        "last_crawled_at": "2023-10-14T10:13:19Z",
                        "error_message": None,
                        "created_at": "2023-10-14T10:02:00Z",
                        "updated_at": "2023-10-14T10:13:19Z",
                    }
                ]
            },
            response_only=True,
        )
    ],
    tags=["Crawl"],
)
class CrawlJobListView(APIView):
    def get(self, request):
        limit = int(request.query_params.get("limit", 100) or 100)
        queryset = CrawlUrlModel.objects.order_by("-updated_at")[:limit]
        serializer = CrawlJobSerializer(queryset, many=True)
        response = CrawlJobListResponseSerializer(data={"results": serializer.data})
        response.is_valid(raise_exception=False)
        return Response(response.data, status=status.HTTP_200_OK)


@extend_schema(
    summary="Get details on a single crawl job.",
    description="Fetches a crawl job's details by unique job_id. Returns job status, URL, and related metadata.",
    request=None,
    parameters=[
        {
            "name": "job_id",
            "required": True,
            "in": "path",
            "description": "Unique Job ID.",
            "type": "string",
        }
    ],
    responses={
        200: CrawlJobSerializer,
        400: OpenApiTypes.OBJECT,
        401: OpenApiTypes.OBJECT,
        403: OpenApiTypes.OBJECT,
        404: OpenApiTypes.OBJECT,
        500: OpenApiTypes.OBJECT,
    },
    examples=[
        OpenApiExample(
            "Crawl Job Detail",
            description="Selected crawl job details.",
            value={
                "id": "c1b2...",
                "url": "https://python.org",
                "depth": 0,
                "status": "pending",
                "last_discovered_at": None,
                "last_crawled_at": None,
                "error_message": None,
                "created_at": "2023-10-14T10:02:00Z",
                "updated_at": "2023-10-14T10:02:00Z",
            },
            response_only=True,
        ),
        OpenApiExample(
            "Not Found",
            description="Returned if crawl job_id doesn't exist.",
            value={"detail": "Not found."},
            status_codes=["404"],
        ),
    ],
    tags=["Crawl"],
)
class CrawlJobDetailView(APIView):
    def get(self, request, job_id: str):
        job = get_object_or_404(CrawlUrlModel, pk=job_id)
        serializer = CrawlJobSerializer(job)
        return Response(serializer.data)
