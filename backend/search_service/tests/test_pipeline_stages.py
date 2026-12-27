import importlib.util
import io
import shutil
import tempfile
from datetime import datetime
from unittest.mock import patch

from django.test import TestCase

from search_service.ingestion.blob_store import FileSystemBlobStore, S3BlobStore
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
from search_service.infrastructure.models import CrawlUrlModel, RecrawlJobModel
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


class _AllowRobots:
    def __init__(self, allowed=True, delay=None):
        self._allowed = allowed
        self._delay = delay

    def is_allowed(self, url: str) -> bool:
        return self._allowed

    def crawl_delay(self, url: str):
        return self._delay


class _FakeResponse:
    def __init__(
        self,
        html: str = "",
        status_code: int = 200,
        headers: dict | None = None,
    ):
        self.text = html
        self.status_code = status_code
        self.headers = {"Content-Type": "text/html", **(headers or {})}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _FakeClient:
    def __init__(self, response_factory):
        self._response_factory = response_factory
        self.requests = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url, headers=None, timeout=None):
        self.requests.append({"url": url, "headers": dict(headers or {})})
        return self._response_factory(url, headers or {})


class _FakeS3Client:
    def __init__(self):
        self.objects = {}

    def put_object(self, Bucket, Key, Body, ContentType=None):
        self.objects[(Bucket, Key)] = Body

    def get_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            err = RuntimeError("NoSuchKey")
            err.response = {"Error": {"Code": "NoSuchKey"}}
            raise err
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}


class PipelineStageTests(TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._settings_ctx = self.settings(
            RAW_BLOB_STORE_PATH=self.tmpdir,
            RAW_BLOB_STORE_BACKEND="filesystem",
            CRAWLER_PER_DOMAIN_DELAY_SECONDS=0.0,
        )
        self._settings_ctx.enable()

    def tearDown(self):
        self._settings_ctx.disable()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_raw_fetch_worker_emits_blob_key_payload_without_raw_html(self):
        url = "https://example.com/"
        CrawlUrlModel.objects.create(url=url, depth=0, status="pending")
        worker = RawFetchWorker(
            concurrency=1,
            timeout=1.0,
            per_domain_delay=0.0,
            robots=_AllowRobots(True),
            blob_store=FileSystemBlobStore(self.tmpdir),
        )
        worker.producer = _StubProducer()

        fake_client = _FakeClient(
            lambda _u, _h: _FakeResponse(
                "<html><body>Hello</body></html>",
                headers={
                    "ETag": '"v1"',
                    "Last-Modified": "Sat, 26 Dec 2026 12:00:00 GMT",
                },
            )
        )
        with patch(
            "search_service.ingestion.workers.httpx.AsyncClient",
            lambda *a, **k: fake_client,
        ):
            worker.process_batch([RawFetchRequest(url=url, depth=0)])

        self.assertEqual(len(worker.producer.published), 1)
        payload = worker.producer.published[0]
        self.assertEqual(payload["url"], url)
        self.assertNotIn("html", payload)
        self.assertTrue(payload["blob_key"])
        self.assertEqual(payload["content_type"], "text/html")
        self.assertTrue(payload["content_hash"])
        stored_html = worker.blob_store.read_html(payload["blob_key"])
        self.assertIn("Hello", stored_html)

        frontier_row = CrawlUrlModel.objects.get(url=url)
        self.assertEqual(frontier_row.status, "completed")
        self.assertEqual(frontier_row.etag, '"v1"')
        self.assertEqual(frontier_row.last_modified, "Sat, 26 Dec 2026 12:00:00 GMT")
        self.assertEqual(frontier_row.content_hash, payload["content_hash"])

    def test_raw_fetch_worker_enforces_robots_and_skips_disallowed(self):
        url = "https://example.com/private"
        CrawlUrlModel.objects.create(url=url, depth=0, status="pending")
        worker = RawFetchWorker(
            concurrency=1,
            timeout=1.0,
            per_domain_delay=0.0,
            robots=_AllowRobots(False),
            blob_store=FileSystemBlobStore(self.tmpdir),
        )
        worker.producer = _StubProducer()
        fake_client = _FakeClient(lambda _u, _h: _FakeResponse("<html>secret</html>"))

        with patch(
            "search_service.ingestion.workers.httpx.AsyncClient",
            lambda *a, **k: fake_client,
        ):
            worker.process_batch([RawFetchRequest(url=url, depth=0)])

        self.assertEqual(len(fake_client.requests), 0)
        self.assertEqual(len(worker.producer.published), 0)
        self.assertEqual(len(worker.producer.dlq), 0)
        row = CrawlUrlModel.objects.get(url=url)
        self.assertEqual(row.status, "skipped")
        self.assertIn("robots.txt", row.error_message)

    def test_raw_fetch_worker_sends_conditional_headers_and_handles_304(self):
        url = "https://example.com/docs"
        CrawlUrlModel.objects.create(
            url=url,
            depth=0,
            status="pending",
            etag='"etag-123"',
            last_modified="Sat, 26 Dec 2026 10:00:00 GMT",
            content_hash="existinghash",
        )
        worker = RawFetchWorker(
            concurrency=1,
            timeout=1.0,
            per_domain_delay=0.0,
            robots=_AllowRobots(True),
            blob_store=FileSystemBlobStore(self.tmpdir),
        )
        worker.producer = _StubProducer()
        fake_client = _FakeClient(lambda _u, _h: _FakeResponse("", status_code=304))

        with patch(
            "search_service.ingestion.workers.httpx.AsyncClient",
            lambda *a, **k: fake_client,
        ):
            worker.process_batch([RawFetchRequest(url=url, depth=0)])

        self.assertEqual(len(fake_client.requests), 1)
        sent_headers = fake_client.requests[0]["headers"]
        self.assertEqual(sent_headers["If-None-Match"], '"etag-123"')
        self.assertEqual(
            sent_headers["If-Modified-Since"], "Sat, 26 Dec 2026 10:00:00 GMT"
        )
        self.assertEqual(len(worker.producer.published), 0)
        row = CrawlUrlModel.objects.get(url=url)
        self.assertEqual(row.status, "completed")
        self.assertEqual(row.content_hash, "existinghash")

    def test_raw_fetch_worker_skips_unchanged_content_hash_on_recrawl(self):
        url = "https://example.com/static"
        blob_store = FileSystemBlobStore(self.tmpdir)
        html = "<html><body>Unchanged</body></html>"
        existing_hash, _ = blob_store.save_html(html)
        CrawlUrlModel.objects.create(
            url=url,
            depth=0,
            status="pending",
            content_hash=existing_hash,
        )
        worker = RawFetchWorker(
            concurrency=1,
            timeout=1.0,
            per_domain_delay=0.0,
            robots=_AllowRobots(True),
            blob_store=blob_store,
        )
        worker.producer = _StubProducer()
        fake_client = _FakeClient(lambda _u, _h: _FakeResponse(html, status_code=200))

        with patch(
            "search_service.ingestion.workers.httpx.AsyncClient",
            lambda *a, **k: fake_client,
        ):
            worker.process_batch([RawFetchRequest(url=url, depth=0)])

        self.assertEqual(len(worker.producer.published), 0)
        self.assertEqual(CrawlUrlModel.objects.get(url=url).status, "completed")

    def test_s3_blob_store_roundtrip_and_missing_key(self):
        fake_s3 = _FakeS3Client()
        store = S3BlobStore(bucket="malaika-raw", prefix="pages", client=fake_s3)
        content_hash, blob_key = store.save_html("<html>S3 blob</html>")
        self.assertTrue(blob_key.startswith("pages/"))
        self.assertEqual(store.read_html(blob_key), "<html>S3 blob</html>")
        self.assertEqual(store.read_html(content_hash), "<html>S3 blob</html>")
        self.assertIsNone(store.read_html("pages/00/missing.html"))

    def test_parse_worker_loads_html_from_blob_key_and_enqueues_links(self):
        blob_store = FileSystemBlobStore(self.tmpdir)
        html = """
        <html lang="en"><head><title>Page</title></head>
        <body><a href="https://links.example.com/page">Link</a></body></html>
        """
        content_hash, blob_key = blob_store.save_html(html)
        worker = ParseWorker(blob_store=blob_store)
        worker.producer = _StubProducer()
        fetched = RawFetchedPage(
            url="https://example.com/",
            blob_key=blob_key,
            headers={"Content-Type": "text/html"},
            content_type="text/html",
            fetched_at=datetime.utcnow(),
            content_hash=content_hash,
            depth=0,
        )

        worker.process_batch([fetched])

        self.assertEqual(len(worker.producer.published), 1)
        payload = worker.producer.published[0]
        self.assertEqual(payload["url"], fetched.url)
        self.assertIn("https://links.example.com/page", payload["links"])
        self.assertEqual(payload["language"], "en")
        self.assertTrue(
            CrawlUrlModel.objects.filter(url="https://links.example.com/page").exists()
        )

    def test_parse_worker_routes_missing_blob_to_dlq(self):
        worker = ParseWorker(blob_store=FileSystemBlobStore(self.tmpdir))
        worker.producer = _StubProducer()
        fetched = RawFetchedPage(
            url="https://example.com/missing",
            blob_key="00/nonexistent.html",
            content_hash="00" * 32,
            fetched_at=datetime.utcnow(),
        )

        worker.process_batch([fetched])

        self.assertEqual(len(worker.producer.published), 0)
        self.assertEqual(len(worker.producer.dlq), 1)
        self.assertEqual(worker.producer.dlq[0]["blob_key"], "00/nonexistent.html")

    def test_enrichment_worker_uses_stable_canonical_url_upsert_key(self):
        worker = EnrichmentWorker()
        worker.producer = _StubProducer()
        first_body = (
            "Malaika indexes domain-scoped documentation with strict freshness SLAs, "
            "deterministic inverted-index retrieval, replayable raw HTML blob storage, "
            "and verifiable provenance metadata across every crawled document version."
        )
        second_body = (
            "Malaika updated its domain-scoped documentation pipeline with clean "
            "Markdown extraction, heading-aware passage chunking, SimHash deduplication, "
            "and link-graph domain authority signals for accurate agent retrieval."
        )
        first = ParsedPage(
            url="HTTPS://Example.COM/path#top",
            title="Example v1",
            text=first_body,
            markdown=f"# Example v1\n\n{first_body}",
            language="en",
            links=[],
            content_hash="hash_v1",
            fetched_at=datetime.utcnow(),
            depth=0,
        )
        second = ParsedPage(
            url="https://example.com/path",
            title="Example v2",
            text=second_body,
            markdown=f"# Example v2\n\n{second_body}",
            language="en",
            links=[],
            content_hash="hash_v2",
            fetched_at=datetime.utcnow(),
            depth=0,
        )

        worker.process_batch([first, second])

        self.assertEqual(len(worker.producer.published), 2)
        self.assertEqual(
            worker.producer.published[0]["dedupe_key"],
            worker.producer.published[1]["dedupe_key"],
        )
        self.assertEqual(worker.producer.published[0]["content_hash"], "hash_v1")
        self.assertEqual(worker.producer.published[1]["content_hash"], "hash_v2")

    def test_bulk_index_worker_routes_per_item_errors_to_dlq(self):
        es_available = importlib.util.find_spec("elasticsearch") is not None
        if not es_available:
            self.skipTest(
                "elasticsearch client not installed; skipping index worker test"
            )

        dlq_stub = _StubProducer()
        worker = BulkIndexWorker(
            batch_size=2,
            batch_bytes=1024 * 1024,
            dlq_publisher=dlq_stub,
        )
        worker._connect = lambda: object()  # type: ignore

        def _fake_bulk(client, actions, raise_on_error=False, raise_on_exception=False):
            return (
                1,
                [
                    {
                        "index": {
                            "_id": "key2",
                            "status": 400,
                            "error": {"type": "mapper_parsing_exception"},
                        }
                    }
                ],
            )

        worker._bulk = _fake_bulk  # type: ignore

        docs = [
            EnrichedDocument(
                url="https://example.com/ok",
                title="OK",
                content="body",
                language="en",
                dedupe_key="key1",
                backlinks=[],
                embeddings=None,
                content_hash="hash1",
                discovered_at=datetime.utcnow(),
                fetched_at=datetime.utcnow(),
                depth=0,
            ),
            EnrichedDocument(
                url="https://example.com/bad",
                title="Bad",
                content="body",
                language="en",
                dedupe_key="key2",
                backlinks=[],
                embeddings=None,
                content_hash="hash2",
                discovered_at=datetime.utcnow(),
                fetched_at=datetime.utcnow(),
                depth=0,
            ),
        ]

        worker.run(docs)

        self.assertEqual(len(dlq_stub.dlq), 1)
        failed = dlq_stub.dlq[0]
        self.assertEqual(failed["_id"], "key2")
        self.assertEqual(failed["url"], "https://example.com/bad")
        self.assertEqual(failed["status"], 400)
        self.assertEqual(failed["action"]["_source"]["content_hash"], "hash2")

    def test_bulk_index_worker_routes_whole_batch_to_dlq_on_transport_error(self):
        es_available = importlib.util.find_spec("elasticsearch") is not None
        if not es_available:
            self.skipTest(
                "elasticsearch client not installed; skipping index worker test"
            )

        dlq_stub = _StubProducer()
        worker = BulkIndexWorker(
            batch_size=2,
            batch_bytes=1024 * 1024,
            dlq_publisher=dlq_stub,
        )
        worker._connect = lambda: object()  # type: ignore

        def _boom(*args, **kwargs):
            raise ConnectionError("elasticsearch unavailable")

        worker._bulk = _boom  # type: ignore

        docs = [
            EnrichedDocument(
                url="https://example.com/a",
                title="A",
                content="body",
                language="en",
                dedupe_key="keyA",
                backlinks=[],
                embeddings=None,
                content_hash="hashA",
                discovered_at=datetime.utcnow(),
                fetched_at=datetime.utcnow(),
                depth=0,
            )
        ]

        worker.run(docs)

        self.assertEqual(len(dlq_stub.dlq), 1)
        self.assertEqual(dlq_stub.dlq[0]["_id"], "keyA")
        self.assertIn("elasticsearch unavailable", dlq_stub.dlq[0]["error"])

    def test_raw_fetch_worker_respects_per_domain_and_robots_crawl_delay(self):
        from search_service.ingestion.robots import RobotsCache

        class _FakeSession:
            def get(self, url, timeout=None, headers=None):
                return _FakeResponse(
                    "User-agent: *\nCrawl-delay: 2\nDisallow: /admin\n",
                    status_code=200,
                )

        robots = RobotsCache(user_agent="malaika-bot/1.0", session=_FakeSession())
        self.assertFalse(robots.is_allowed("https://example.com/admin/panel"))
        self.assertTrue(robots.is_allowed("https://example.com/public"))
        self.assertEqual(robots.crawl_delay("https://example.com/public"), 2.0)

        url1 = "https://example.com/p1"
        url2 = "https://example.com/p2"
        CrawlUrlModel.objects.create(url=url1, depth=0, status="pending")
        CrawlUrlModel.objects.create(url=url2, depth=0, status="pending")

        worker = RawFetchWorker(
            concurrency=2,
            timeout=1.0,
            per_domain_delay=0.05,
            robots=_AllowRobots(True, delay=0.1),
            blob_store=FileSystemBlobStore(self.tmpdir),
        )
        worker.producer = _StubProducer()
        fake_client = _FakeClient(
            lambda u, _h: _FakeResponse(f"<html><body>{u}</body></html>")
        )
        sleep_calls = []

        async def _fake_sleep(seconds):
            sleep_calls.append(seconds)

        with patch(
            "search_service.ingestion.workers.httpx.AsyncClient",
            lambda *a, **k: fake_client,
        ), patch("search_service.ingestion.workers.asyncio.sleep", _fake_sleep):
            worker.process_batch(
                [RawFetchRequest(url=url1, depth=0), RawFetchRequest(url=url2, depth=0)]
            )

        self.assertEqual(len(worker.producer.published), 2)
        self.assertEqual(len(sleep_calls), 1)
        self.assertGreater(sleep_calls[0], 0.0)
        self.assertLessEqual(sleep_calls[0], 0.1)

    def test_recrawl_worker_marks_job_completed(self):
        job = RecrawlJobModel.objects.create(url="https://example.com/")
        cmd = RecrawlCmd()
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
