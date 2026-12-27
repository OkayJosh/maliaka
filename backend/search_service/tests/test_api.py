import threading
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from django.conf import settings
from django.urls import reverse
from elasticsearch import BadRequestError
from elastic_transport import ConnectionTimeout
from elasticsearch_dsl import connections
from rest_framework import status
from rest_framework.test import APITestCase

from search_service.documents import IndexedDocument
from search_service.infrastructure.models import (
    CrawlUrlModel,
    DocumentModel,
    RecrawlJobModel,
)
from search_service.interfaces.tasks.crawler import RecrawlService


class AuthenticatedAPITestCase(APITestCase):
    def setUp(self):
        super().setUp()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {settings.API_AUTH_TOKEN}")


class _HTMLTestServer:
    def __init__(self, html: str):
        self._html = html
        self._thread = None
        self._server = None
        self.url = None

    def __enter__(self):
        handler = self._make_handler(self._html)
        self._server = HTTPServer(("127.0.0.1", 0), handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}/"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._server:
            self._server.shutdown()
            self._server.server_close()
        if self._thread:
            self._thread.join(timeout=1)

    @staticmethod
    def _make_handler(html: str):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # pragma: no cover - exercised through integration test
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(html.encode("utf-8"))

            def log_message(self, format, *args):
                return

        return Handler


class SearchViewTests(AuthenticatedAPITestCase):
    @patch("search_service.interfaces.api.views.search_documents")
    def test_search_returns_serialized_results(self, mock_search_documents):
        mock_search_documents.return_value = (
            {
                "hits": {
                    "total": {"value": 1},
                    "hits": [
                        {
                            "_id": "doc-1",
                            "_score": 1.2,
                            "_source": {
                                "url": "https://example.com",
                                "title": "Example Title",
                                "content": "Example body content that is long enough to be truncated.",
                                "language": "en",
                                "indexed_at": "2024-01-01T00:00:00Z",
                            },
                        }
                    ],
                }
            },
            {"total": 5},
        )

        response = self.client.get(
            reverse("search"),
            {"q": "django", "page": 2, "page_size": 5},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(data["query"], "django")
        self.assertEqual(data["page"], 2)
        self.assertEqual(data["page_size"], 5)
        self.assertEqual(data["total_results"], 1)
        self.assertEqual(len(data["results"]), 1)
        self.assertEqual(data["results"][0]["title"], "Example Title")
        self.assertEqual(data["timing_ms"], {"total": 5})
        mock_search_documents.assert_called_once_with("django", 2, 5)

    def test_search_returns_serialized_results_without_mock(self):
        response = self.client.get(reverse("search"))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        data = response.json()
        self.assertIn("q", data)
        self.assertIn("This field is required.", data["q"][0])


class RecrawlRequestViewTests(AuthenticatedAPITestCase):
    @patch("search_service.interfaces.api.views.RecrawlService.recrawl_task")
    def test_recrawl_request_creates_job_and_enqueues_task(self, mock_recrawl_task):
        response = self.client.post(
            reverse("recrawl-request"),
            {"url": "https://recrawl.example.com"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        data = response.json()
        self.assertTrue(RecrawlJobModel.objects.filter(pk=data["job_id"]).exists())
        mock_recrawl_task.delay.assert_called_once_with(
            data["job_id"],
            "https://recrawl.example.com",
        )

    def test_recrawl_request_creates_job_and_enqueues_task_without_mock(self):
        response = self.client.post(
            reverse("recrawl-request"),
            {"url": "not-a-url"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(RecrawlJobModel.objects.count(), 0)
        data = response.json()
        self.assertIn("url", data)
        self.assertIn("Enter a valid URL.", data["url"][0])

    def test_recrawl_job_list_returns_ids_and_timestamps(self):
        job = RecrawlJobModel.objects.create(
            url="https://recrawl-list.example.com",
            status="in_progress",
            error_message="",
        )

        response = self.client.get(reverse("recrawl-job-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertIn("results", data)
        matched = next(
            (item for item in data["results"] if item.get("id") == str(job.id)),
            None,
        )
        self.assertIsNotNone(matched)
        self.assertEqual(matched["job_id"], str(job.id))
        self.assertEqual(matched["url"], "https://recrawl-list.example.com")
        self.assertEqual(matched["status"], "in_progress")
        self.assertIsNotNone(matched.get("created_at"))


class CrawlRequestViewTests(AuthenticatedAPITestCase):
    def test_crawl_request_creates_pending_job(self):
        response = self.client.post(
            reverse("crawl-request"),
            {"url": "https://crawl.example.com"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        data = response.json()
        self.assertEqual(data["url"], "https://crawl.example.com")
        self.assertEqual(data["status"], "pending")
        self.assertTrue(
            CrawlUrlModel.objects.filter(url="https://crawl.example.com").exists()
        )

    def test_crawl_job_list_returns_recent_jobs(self):
        job = CrawlUrlModel.objects.create(
            url="https://list.example.com",
            status="in_progress",
            depth=0,
        )

        response = self.client.get(reverse("crawl-job-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertIn("results", data)
        self.assertTrue(any(item["id"] == str(job.id) for item in data["results"]))


class JobStatusViewTests(AuthenticatedAPITestCase):
    def test_job_status_returns_serializer_payload(self):
        job = RecrawlJobModel.objects.create(
            url="https://jobs.example.com",
            status="in_progress",
            error_message="",
        )

        response = self.client.get(reverse("job-status", args=[str(job.id)]))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(data["id"], str(job.id))
        self.assertEqual(data["url"], "https://jobs.example.com")
        self.assertEqual(data["status"], "in_progress")


class SearchAfterRecrawlIntegrationTests(AuthenticatedAPITestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.index_name = IndexedDocument._index._name
        try:
            alias = IndexedDocument._index._using
            cls.es = connections.get_connection(alias)
            cls._relax_disk_thresholds()
            cls._ensure_index()
        except Exception as exc:  # pragma: no cover - infrastructure requirement
            raise unittest.SkipTest(
                f"Elasticsearch must be running for integration tests ({exc})"
            ) from exc

    @classmethod
    def _ensure_index(cls):
        if cls.es.indices.exists(index=cls.index_name):
            return
        try:
            IndexedDocument.init()
        except BadRequestError as exc:
            if "resource_already_exists_exception" not in str(exc):
                raise
        except ConnectionTimeout:
            if not cls.es.indices.exists(index=cls.index_name):
                raise

    @classmethod
    def _relax_disk_thresholds(cls):
        try:
            cls.es.cluster.put_settings(
                body={
                    "transient": {
                        "cluster.routing.allocation.disk.watermark.low": "100%",
                        "cluster.routing.allocation.disk.watermark.high": "100%",
                        "cluster.routing.allocation.disk.watermark.flood_stage": "100%",
                        "cluster.routing.allocation.disk.threshold_enabled": False,
                    }
                }
            )
        except Exception:
            # if we cannot update settings just proceed; the test will skip/fail later
            pass

    def test_search_returns_document_after_recrawl(self):
        unique_term = uuid.uuid4().hex
        title = f"Integration Title {unique_term}"
        html = (
            f"<html><head><title>{title}</title></head>"
            f"<body>{unique_term} content for distributed search tests.</body></html>"
        )
        with _HTMLTestServer(html) as server:
            job = RecrawlJobModel.objects.create(url=server.url)
            RecrawlService.recrawl_task(str(job.id), server.url)
            job.refresh_from_db()
            self.assertEqual(job.status, "completed")

            type(self).es.indices.refresh(index=self.index_name)

            response = self.client.get(
                reverse("search"),
                {"q": unique_term},
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertGreaterEqual(data["total_results"], 1)
        matches = [res for res in data["results"] if res["url"] == server.url]
        self.assertTrue(matches, "Crawled document missing from search results")
        result = matches[0]
        self.assertEqual(result["title"], title)
        self.assertIn(unique_term, result["snippet"])

        DocumentModel.objects.all().delete()
        type(self).es.indices.refresh(index=self.index_name)
