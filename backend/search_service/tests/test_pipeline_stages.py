import importlib.util
import shutil
import tempfile
from datetime import datetime
from unittest.mock import patch

from django.test import TestCase

from search_service.ingestion.blob_store import FileSystemBlobStore
from search_service.ingestion.events import (
    EnrichedDocument,
    ParsedPage,
    RawFetchRequest,
    RawFetchedPage,
)
from search_service.ingestion.workers import (
    BulkIndexWorker,
    EnrichmentWorker,
    ParseWorker,
    RawFetchWorker,
)
from search_service.infrastructure.models import CrawlUrlModel
from search_service.infrastructure.models import RecrawlJobModel
from search_service.management.commands.run_recrawl_worker import Command as RecrawlCmd


class _StubProducer:
    def __init__(self):
        self.published = []
        self.dlq = []

    def publish(self, payload):
        self.published.append(payload)

    def publish_dlq(self, payload):
        self.dlq.append(payload)

    def close(self):
        return


class _FakeResponse:
    def __init__(self, html: str):
        self.text = html
        self.headers = {"Content-Type": "text/html"}

    def raise_for_status(self):
        return


class _FakeClient:
    def __init__(self, html: str):
        self._html = html

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url, headers=None, timeout=None):
        return _FakeResponse(self._html)


class PipelineStageTests(TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._settings_ctx = self.settings(RAW_BLOB_STORE_PATH=self.tmpdir)
        self._settings_ctx.enable()

    def tearDown(self):
        self._settings_ctx.disable()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_raw_fetch_worker_emits_payload_and_updates_frontier(self):
        url = "https://example.com/"
        CrawlUrlModel.objects.create(url=url, depth=0, status="pending")
        worker = RawFetchWorker(concurrency=1, timeout=1.0)
        worker.producer = _StubProducer()
        worker.blob_store = FileSystemBlobStore(self.tmpdir)

        fake_client = lambda *args, **kwargs: _FakeClient(
            "<html><body>Hello</body></html>"
        )  # noqa: E731
        with patch("search_service.ingestion.workers.httpx.AsyncClient", fake_client):
            worker.process_batch([RawFetchRequest(url=url, depth=0)])

        self.assertEqual(len(worker.producer.published), 1)
        payload = worker.producer.published[0]
        self.assertEqual(payload["url"], url)
        self.assertEqual(payload["content_type"], "text/html")
        self.assertTrue(payload["content_hash"])
        stored_html = worker.blob_store.read_html(payload["content_hash"])
        self.assertIn("Hello", stored_html)
        frontier_row = CrawlUrlModel.objects.get(url=url)
        self.assertEqual(frontier_row.status, "completed")

    def test_parse_worker_emits_links_and_enqueues_frontier(self):
        worker = ParseWorker()
        worker.producer = _StubProducer()
        html = """
        <html lang="en"><head><title>Page</title></head>
        <body><a href="https://links.example.com/page">Link</a></body></html>
        """
        fetched = RawFetchedPage(
            url="https://example.com/",
            html=html,
            headers={"Content-Type": "text/html"},
            content_type="text/html",
            fetched_at=datetime.utcnow(),
            content_hash="abc123",
            depth=0,
        )

        worker.process_batch([fetched])

        self.assertEqual(len(worker.producer.published), 1)
        payload = worker.producer.published[0]
        self.assertEqual(payload["url"], fetched.url)
        self.assertIn("links", payload)
        self.assertIn("https://links.example.com/page", payload["links"])
        self.assertEqual(payload["language"], "en")
        self.assertTrue(
            CrawlUrlModel.objects.filter(url="https://links.example.com/page").exists()
        )

    def test_enrichment_worker_adds_dedupe_key(self):
        worker = EnrichmentWorker()
        worker.producer = _StubProducer()
        parsed = ParsedPage(
            url="https://example.com/",
            title="Example",
            text="content body",
            language="en",
            links=[],
            content_hash="hash123",
            fetched_at=datetime.utcnow(),
            depth=0,
        )

        worker.process_batch([parsed])

        self.assertEqual(len(worker.producer.published), 1)
        payload = worker.producer.published[0]
        self.assertEqual(payload["url"], parsed.url)
        self.assertTrue(payload["dedupe_key"])
        self.assertEqual(payload["content_hash"], parsed.content_hash)

    def test_bulk_index_worker_builds_actions(self):
        es_available = importlib.util.find_spec("elasticsearch") is not None
        if not es_available:
            self.skipTest(
                "elasticsearch client not installed; skipping index worker test"
            )

        worker = BulkIndexWorker(batch_size=1, batch_bytes=1024)
        actions = []
        worker._connect = lambda: object()  # type: ignore
        worker._flush = lambda client, batch: actions.append(list(batch))  # type: ignore

        docs = [
            EnrichedDocument(
                url="https://example.com/",
                title="Example",
                content="body",
                language="en",
                dedupe_key="key1",
                backlinks=[],
                embeddings=None,
                content_hash="hash",
                discovered_at=datetime.utcnow(),
                fetched_at=datetime.utcnow(),
                depth=0,
            )
        ]

        worker.run(docs)

        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0][0]["_id"], "key1")

    def test_recrawl_worker_marks_job_completed(self):
        job = RecrawlJobModel.objects.create(url="https://example.com/")
        cmd = RecrawlCmd()
        # Stub publishers and consumers by calling _process_batch directly.
        publisher = _StubProducer()
        cmd._process_batch(
            [
                {
                    "job_id": str(job.id),
                    "url": job.url,
                    "priority": 10,
                    "due_at": datetime.utcnow().isoformat(),
                    "deadline": datetime.utcnow().isoformat(),
                }
            ],
            publisher,
        )
        job.refresh_from_db()
        self.assertEqual(job.status, "completed")
        self.assertEqual(len(publisher.published), 1)
