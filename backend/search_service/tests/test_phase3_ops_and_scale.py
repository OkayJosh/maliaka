from datetime import timedelta
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

from django.conf import settings
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from search_service.infrastructure.index_lifecycle import (
    apply_index_template,
    build_index_template,
    rollover_index_alias,
    versioned_index_name,
)
from search_service.infrastructure.models import (
    CollectionModel,
    CrawlUrlModel,
    RecrawlJobModel,
)
from search_service.infrastructure.telemetry import METRICS, record_pipeline_event
from search_service.ingestion.blob_store import FileSystemBlobStore
from search_service.interfaces.api.auth import mint_collection_api_key


class _FakeESIndices:
    def __init__(self, existing_aliases=None):
        self.templates = {}
        self.created = {}
        self.aliases = dict(existing_aliases or {})
        self.alias_actions = []

    def put_index_template(self, name, body):
        self.templates[name] = body

    def exists(self, index):
        return index in self.created or index in self.aliases

    def create(self, index, body):
        self.created[index] = body

    def get_alias(self, name):
        return {
            idx: {"aliases": {name: {}}}
            for idx, aliases in self.aliases.items()
            if name in aliases
        }

    def update_aliases(self, body):
        self.alias_actions.append(body["actions"])


class _FakeESClient:
    def __init__(self, existing_aliases=None):
        self.indices = _FakeESIndices(existing_aliases=existing_aliases)


class Phase3CollectionsAndOpsAPITests(APITestCase):
    def setUp(self):
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._settings_ctx = self.settings(
            RAW_BLOB_STORE_PATH=self.tmpdir,
            RAW_BLOB_STORE_BACKEND="filesystem",
        )
        self._settings_ctx.enable()
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {settings.API_AUTH_TOKEN}"
        )

    def tearDown(self):
        self._settings_ctx.disable()
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()

    def test_collection_lifecycle_and_scoped_api_key_isolation(self):
        create_resp = self.client.post(
            reverse("collection-list"),
            {
                "slug": "engineering-docs",
                "name": "Engineering Docs",
                "allowed_domains": ["docs.python.org", "kubernetes.io"],
                "recrawl_sla_seconds": 1800,
                "retention_days": 60,
                "create_api_key": True,
            },
            format="json",
        )
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        data = create_resp.json()
        self.assertEqual(data["slug"], "engineering-docs")
        self.assertEqual(data["index_alias"], f"{settings.ES_INDEX}_engineering_docs")
        self.assertIn("api_key", data)
        scoped_token = data["api_key"]["token"]
        self.assertTrue(scoped_token.startswith("mlk_"))

        # Create a second isolated collection to test cross-tenant rejection
        CollectionModel.objects.create(
            slug="regulatory-filings",
            name="Regulatory Filings",
            index_alias=f"{settings.ES_INDEX}_regulatory_filings",
            allowed_domains=["sec.gov"],
        )

        # Authenticate as the collection-scoped key
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {scoped_token}")

        # Allowed: search within bound collection
        with patch(
            "search_service.interfaces.api.views.search_documents",
            return_value=({"hits": {"total": {"value": 0}, "hits": []}}, {"total": 4}),
        ) as mock_search:
            ok_resp = self.client.get(reverse("search"), {"q": "asyncio"})
            self.assertEqual(ok_resp.status_code, status.HTTP_200_OK)
            _, kwargs = mock_search.call_args
            self.assertEqual(
                kwargs["index_name"], f"{settings.ES_INDEX}_engineering_docs"
            )
            self.assertEqual(
                kwargs["filters"].include_domains,
                ["docs.python.org", "kubernetes.io"],
            )

        # Blocked: cross-collection query must fail closed with 403
        cross_resp = self.client.get(
            reverse("search"),
            {"q": "10-k", "collection": "regulatory-filings"},
        )
        self.assertEqual(cross_resp.status_code, status.HTTP_403_FORBIDDEN)

        # Blocked: search-only key cannot access context scope
        eng_col = CollectionModel.objects.get(slug="engineering-docs")
        _, search_only_token = mint_collection_api_key(
            eng_col, name="read-search-only", scopes=["search"]
        )
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {search_only_token}")
        denied_ctx = self.client.get(reverse("context"), {"q": "asyncio"})
        self.assertEqual(denied_ctx.status_code, status.HTTP_403_FORBIDDEN)

    def test_ops_summary_returns_sla_staleness_and_domain_telemetry(self):
        now = timezone.now()
        RecrawlJobModel.objects.create(
            url="https://docs.python.org/3/",
            status="completed",
            started_at=now - timedelta(seconds=30),
            completed_at=now,
            deadline=now + timedelta(minutes=30),
        )
        RecrawlJobModel.objects.create(
            url="https://slow.example.com/",
            status="expired",
            deadline=now - timedelta(minutes=5),
        )
        CrawlUrlModel.objects.create(
            url="https://docs.python.org/3/library/asyncio.html",
            status="completed",
            last_crawled_at=now - timedelta(minutes=10),
        )
        CrawlUrlModel.objects.create(
            url="https://docs.python.org/private",
            status="skipped",
            error_message="Disallowed by robots.txt",
        )

        resp = self.client.get(reverse("ops-summary"))
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        body = resp.json()
        self.assertEqual(body["recrawl"]["expired"], 1)
        self.assertEqual(body["recrawl"]["sla_compliance_pct"], 50.0)
        self.assertIsNotNone(body["recrawl"]["p50_duration_sec"])
        self.assertEqual(body["frontier"]["robots_skipped"], 1)
        self.assertIsNotNone(body["frontier"]["p50_staleness_min"])

    def test_ops_diff_compares_stored_blobs_as_clean_markdown(self):
        store = FileSystemBlobStore(self.tmpdir)
        h1, _ = store.save_html(
            "<html><body><main><h1>Policy</h1><p>Original terms.</p></main></body></html>"
        )
        h2, _ = store.save_html(
            "<html><body><main><h1>Policy</h1><p>Updated terms for 2026.</p></main></body></html>"
        )

        resp = self.client.get(
            reverse("ops-diff"),
            {"from_hash": h1, "to_hash": h2, "url": "https://example.com/policy"},
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        data = resp.json()
        self.assertEqual(data["added_lines"], 1)
        self.assertEqual(data["removed_lines"], 1)
        self.assertTrue(any("+Updated terms for 2026." in line for line in data["diff_lines"]))

    def test_prometheus_metrics_and_healthz_endpoints(self):
        METRICS.reset()
        record_pipeline_event("fetch", "ok")
        # Trigger one API call so middleware records HTTP metrics
        self.client.get(reverse("ops-summary"))

        health_resp = self.client.get("/healthz")
        self.assertEqual(health_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(health_resp.json()["status"], "ok")

        metrics_resp = self.client.get("/metrics")
        self.assertEqual(metrics_resp.status_code, status.HTTP_200_OK)
        text = metrics_resp.content.decode("utf-8")
        self.assertIn("malaika_pipeline_messages_total", text)
        self.assertIn("malaika_http_requests_total", text)
        self.assertIn("malaika_http_request_duration_seconds_bucket", text)


class Phase3IndexLifecycleAndBenchmarkTests(TestCase):
    def test_index_template_and_atomic_alias_rollover(self):
        template = build_index_template(
            "search_documents", shards=3, replicas=1, refresh_interval="5s"
        )
        self.assertEqual(template["index_patterns"], ["search_documents-v*"])
        self.assertEqual(template["template"]["settings"]["number_of_shards"], 3)
        self.assertEqual(template["template"]["settings"]["number_of_replicas"], 1)
        self.assertEqual(
            template["template"]["mappings"]["properties"]["embeddings"]["type"],
            "dense_vector",
        )

        fake_es = _FakeESClient(
            existing_aliases={"search_documents-v000001": ["search_documents"]}
        )
        tpl_name = apply_index_template(fake_es, "search_documents", shards=3, replicas=1)
        self.assertEqual(tpl_name, "search_documents-template")

        new_idx = versioned_index_name("search_documents", 2)
        result = rollover_index_alias(
            fake_es, "search_documents", new_idx, shards=3, replicas=1
        )
        self.assertEqual(result["new_index"], "search_documents-v000002")
        self.assertEqual(result["removed_indices"], ["search_documents-v000001"])
        self.assertEqual(
            fake_es.indices.alias_actions[0],
            [
                {
                    "remove": {
                        "index": "search_documents-v000001",
                        "alias": "search_documents",
                    }
                },
                {
                    "add": {
                        "index": "search_documents-v000002",
                        "alias": "search_documents",
                        "is_write_index": True,
                    }
                },
            ],
        )

    def test_benchmark_suite_runs_and_achieves_high_recall(self):
        repo_root = str(Path(__file__).resolve().parents[3])
        if repo_root not in sys.path:
            sys.path.insert(0, repo_root)
        from benchmarks.run_benchmarks import run_benchmark

        report = run_benchmark(iterations=10)
        self.assertGreater(report["extraction_stage"]["pages_per_sec"], 0)
        self.assertGreater(report["enrichment_stage"]["docs_per_sec"], 0)
        self.assertEqual(
            report["hybrid_retrieval"]["quality"]["hybrid_rerank"]["recall_at_10"], 1.0
        )
        self.assertGreaterEqual(
            report["hybrid_retrieval"]["quality"]["hybrid_rerank"]["mrr_at_10"], 0.9
        )
