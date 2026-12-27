import json
import sys
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from search_service.application.services import build_context_response
from search_service.infrastructure.hybrid_ranking import (
    reciprocal_rank_fusion,
    rerank_hits,
)
from search_service.infrastructure.search_client import (
    SearchFilters,
    build_filter_clauses,
    search_documents,
)
from search_service.ingestion.embeddings import (
    HashEmbeddingProvider,
    OpenAICompatibleEmbeddingProvider,
)

REPO_ROOT = str(Path(__file__).resolve().parents[3])
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from integrations.adapters.langchain import MalaikaRetriever
from integrations.adapters.llamaindex import MalaikaLlamaIndexRetriever
from integrations.adapters.open_webui import Tools as OpenWebUITools
from integrations.mcp_server.server import MalaikaMCPServer


class _FakeMalaikaClient:
    def __init__(self):
        self.calls = []

    def search(self, query, **kwargs):
        self.calls.append(("search", query, kwargs))
        return {"query": query, "total_results": 1, "results": [{"url": "https://docs.malaika.dev/"}]}

    def get_context(self, query, **kwargs):
        self.calls.append(("get_context", query, kwargs))
        return {
            "query": query,
            "max_tokens": kwargs.get("max_tokens", 2000),
            "total_tokens": 24,
            "passages": [
                {
                    "url": "https://docs.malaika.dev/hybrid",
                    "canonical_url": "https://docs.malaika.dev/hybrid",
                    "domain": "docs.malaika.dev",
                    "title": "Hybrid Search",
                    "heading_path": "Hybrid Search > RRF",
                    "markdown": "Combine BM25 and kNN results with Reciprocal Rank Fusion.",
                    "char_start": 0,
                    "char_end": 58,
                    "token_count": 24,
                    "score": 1.9,
                    "fetched_at": "2026-12-26T12:00:00Z",
                    "content_hash": "abc123",
                }
            ],
        }

    def crawl_url(self, url):
        self.calls.append(("crawl_url", url))
        return {"url": url, "status": "pending"}

    def recrawl_url(self, url):
        self.calls.append(("recrawl_url", url))
        return {"id": "job-1", "job_id": "job-1", "url": url, "status": "pending"}

    def push_documents(self, documents):
        self.calls.append(("push_documents", documents))
        return {"accepted": len(documents), "documents": documents}


class HybridRankingAndFilterTests(SimpleTestCase):
    def test_hash_embedding_provider_is_deterministic_and_unit_normalized(self):
        provider = HashEmbeddingProvider(dimensions=64)
        v1 = provider.embed("sovereign web index retrieval")
        v2 = provider.embed("sovereign web index retrieval")
        v3 = provider.embed("sourdough bread recipe")

        self.assertEqual(len(v1), 64)
        self.assertEqual(v1, v2)
        self.assertNotEqual(v1, v3)
        norm_sq = sum(x * x for x in v1)
        self.assertAlmostEqual(norm_sq, 1.0, places=3)

    def test_openai_compatible_embedding_provider_posts_expected_payload(self):
        captured = {}

        class _FakeResp:
            def raise_for_status(self):
                return

            def json(self):
                return {"data": [{"embedding": [0.25, 0.5, 0.75]}]}

        class _FakeClient:
            def post(self, url, json=None, headers=None, timeout=None):
                captured["url"] = url
                captured["json"] = json
                captured["headers"] = headers
                return _FakeResp()

        provider = OpenAICompatibleEmbeddingProvider(
            api_url="https://embeddings.local/v1/embeddings",
            model="nomic-embed-text",
            dimensions=3,
            api_key="test-key",
            client=_FakeClient(),
        )
        vec = provider.embed("hello hybrid search")
        self.assertEqual(vec, [0.25, 0.5, 0.75])
        self.assertEqual(captured["url"], "https://embeddings.local/v1/embeddings")
        self.assertEqual(captured["json"]["model"], "nomic-embed-text")
        self.assertEqual(captured["headers"]["Authorization"], "Bearer test-key")

    def test_reciprocal_rank_fusion_boosts_documents_present_in_both_lists(self):
        bm25 = [
            {"_id": "a", "_score": 5.0, "_source": {"title": "A"}},
            {"_id": "b", "_score": 4.0, "_source": {"title": "B"}},
        ]
        knn = [
            {"_id": "b", "_score": 0.95, "_source": {"title": "B"}},
            {"_id": "c", "_score": 0.90, "_source": {"title": "C"}},
        ]

        fused = reciprocal_rank_fusion([bm25, knn], k=60)
        self.assertEqual([h["_id"] for h in fused], ["b", "a", "c"])
        self.assertGreater(fused[0]["_score"], fused[1]["_score"])

    def test_rerank_hits_promotes_exact_phrase_and_title_coverage(self):
        hits = [
            {
                "_id": "weak",
                "_score": 1.0,
                "_source": {
                    "title": "General Notes",
                    "content": "Miscellaneous notes about infrastructure.",
                    "authority_score": 0.1,
                    "quality_score": 0.5,
                },
            },
            {
                "_id": "strong",
                "_score": 1.0,
                "_source": {
                    "title": "Reciprocal Rank Fusion Guide",
                    "content": "Reciprocal rank fusion merges lexical and vector search.",
                    "authority_score": 0.8,
                    "quality_score": 0.95,
                },
            },
        ]
        ranked = rerank_hits("reciprocal rank fusion", hits)
        self.assertEqual(ranked[0]["_id"], "strong")

    def test_build_filter_clauses_builds_domain_language_freshness_and_source_filters(
        self,
    ):
        filters = SearchFilters(
            include_domains=["WWW.Docs.Python.org", "kubernetes.io"],
            exclude_domains=["spam.example.com"],
            language="EN",
            published_after="2026-01-01",
            indexed_after="2026-12-01T00:00:00Z",
            source_type="push",
        )
        must_filters, must_not = build_filter_clauses(filters)

        self.assertIn({"terms": {"domain": ["docs.python.org", "kubernetes.io"]}}, must_filters)
        self.assertIn({"term": {"language": "en"}}, must_filters)
        self.assertIn({"term": {"source_type": "push"}}, must_filters)
        self.assertIn({"range": {"published_at": {"gte": "2026-01-01"}}}, must_filters)
        self.assertIn(
            {"range": {"indexed_at": {"gte": "2026-12-01T00:00:00Z"}}}, must_filters
        )
        self.assertEqual(must_not, [{"terms": {"domain": ["spam.example.com"]}}])

    def test_hybrid_search_documents_combines_bm25_and_knn_with_rrf(self):
        bm25_payload = {
            "hits": {
                "total": {"value": 2},
                "hits": [
                    {"_id": "d1", "_score": 3.0, "_source": {"url": "https://a.dev/1", "title": "BM25 Top"}},
                    {"_id": "d2", "_score": 2.0, "_source": {"url": "https://a.dev/2", "title": "Shared"}},
                ],
            }
        }
        knn_payload = {
            "hits": {
                "total": {"value": 2},
                "hits": [
                    {"_id": "d2", "_score": 0.92, "_source": {"url": "https://a.dev/2", "title": "Shared"}},
                    {"_id": "d3", "_score": 0.88, "_source": {"url": "https://a.dev/3", "title": "Vector Only"}},
                ],
            }
        }

        with patch(
            "search_service.infrastructure.search_client._execute_bm25",
            return_value=bm25_payload,
        ), patch(
            "search_service.infrastructure.search_client._execute_knn",
            return_value=knn_payload,
        ):
            payload, timing = search_documents(
                "hybrid query", page=1, page_size=5, mode="hybrid", rerank=False
            )

        ids = [h["_id"] for h in payload["hits"]["hits"]]
        self.assertEqual(ids, ["d2", "d1", "d3"])
        self.assertIn("total", timing)

    def test_build_context_response_enforces_token_budget_with_provenance(self):
        es_response = {
            "hits": {
                "total": {"value": 1},
                "hits": [
                    {
                        "_id": "doc-1",
                        "_score": 2.5,
                        "_source": {
                            "url": "https://docs.malaika.dev/guide",
                            "canonical_url": "https://docs.malaika.dev/guide",
                            "domain": "docs.malaika.dev",
                            "title": "Malaika Guide",
                            "indexed_at": "2026-12-26T10:00:00Z",
                            "content_hash": "hash123",
                            "language": "en",
                            "chunks": [
                                {
                                    "chunk_index": 0,
                                    "heading": "Hybrid Search",
                                    "heading_path": "Malaika Guide > Hybrid Search",
                                    "text": "Hybrid search fuses BM25 lexical scoring with kNN vector retrieval using RRF.",
                                    "char_start": 0,
                                    "char_end": 78,
                                    "token_count": 20,
                                },
                                {
                                    "chunk_index": 1,
                                    "heading": "Long Appendix",
                                    "heading_path": "Malaika Guide > Long Appendix",
                                    "text": " ".join(["appendix"] * 200),
                                    "char_start": 80,
                                    "char_end": 1800,
                                    "token_count": 260,
                                },
                            ],
                        },
                    }
                ],
            }
        }

        dto = build_context_response(
            "hybrid search", es_response, max_tokens=100, timing_ms={"total": 12}
        )
        self.assertEqual(len(dto.passages), 1)
        self.assertLessEqual(dto.total_tokens, 100)
        self.assertEqual(dto.passages[0].heading_path, "Malaika Guide > Hybrid Search")
        self.assertEqual(dto.passages[0].content_hash, "hash123")


class Phase2AgentAPITests(APITestCase):
    def setUp(self):
        super().setUp()
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {settings.API_AUTH_TOKEN}"
        )

    @patch("search_service.interfaces.api.views.search_documents")
    def test_search_view_passes_filters_hybrid_mode_and_rerank(self, mock_search):
        mock_search.return_value = ({"hits": {"total": {"value": 0}, "hits": []}}, {"total": 7})

        response = self.client.get(
            reverse("search"),
            {
                "q": "asyncio",
                "mode": "hybrid",
                "rerank": "true",
                "include_domains": "docs.python.org,peps.python.org",
                "exclude_domains": "spam.example.com",
                "language": "en",
                "published_after": "2026-01-01",
                "source_type": "crawler",
            },
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        _, kwargs = mock_search.call_args
        self.assertEqual(kwargs["mode"], "hybrid")
        self.assertTrue(kwargs["rerank"])
        self.assertEqual(
            kwargs["filters"].include_domains, ["docs.python.org", "peps.python.org"]
        )
        self.assertEqual(kwargs["filters"].exclude_domains, ["spam.example.com"])
        self.assertEqual(kwargs["filters"].language, "en")
        self.assertEqual(kwargs["filters"].published_after, "2026-01-01")
        self.assertEqual(kwargs["filters"].source_type, "crawler")

    @patch("search_service.interfaces.api.views.search_documents")
    def test_context_endpoint_returns_token_budgeted_passages(self, mock_search):
        mock_search.return_value = (
            {
                "hits": {
                    "total": {"value": 1},
                    "hits": [
                        {
                            "_id": "doc-ctx",
                            "_score": 1.75,
                            "_source": {
                                "url": "https://docs.malaika.dev/context",
                                "canonical_url": "https://docs.malaika.dev/context",
                                "domain": "docs.malaika.dev",
                                "title": "Context API",
                                "indexed_at": "2026-12-26T15:00:00Z",
                                "content_hash": "ctxhash",
                                "language": "en",
                                "chunks": [
                                    {
                                        "chunk_index": 0,
                                        "heading": "Token Budgets",
                                        "heading_path": "Context API > Token Budgets",
                                        "text": "Cap passage outputs cleanly with max_tokens.",
                                        "char_start": 0,
                                        "char_end": 44,
                                        "token_count": 12,
                                    }
                                ],
                            },
                        }
                    ],
                }
            },
            {"total": 9},
        )

        response = self.client.get(
            reverse("context"),
            {"q": "token budgets", "max_tokens": 500, "mode": "hybrid"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(data["query"], "token budgets")
        self.assertEqual(data["max_tokens"], 500)
        self.assertEqual(data["total_tokens"], 12)
        self.assertEqual(len(data["passages"]), 1)
        self.assertEqual(data["passages"][0]["content_hash"], "ctxhash")

    @patch("search_service.interfaces.api.views.publish_parsed_pages")
    def test_push_index_endpoint_accepts_single_and_batch_documents(self, mock_publish):
        single_resp = self.client.post(
            reverse("push-index"),
            {
                "url": "https://internal.company.dev/runbook",
                "html": "<html><head><title>Runbook</title></head><body><main><h1>Incident Runbook</h1><p>Restart workers cleanly.</p></main></body></html>",
                "source_type": "webhook",
            },
            format="json",
        )
        self.assertEqual(single_resp.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(single_resp.json()["accepted"], 1)
        payloads = mock_publish.call_args[0][0]
        self.assertEqual(payloads[0]["title"], "Runbook")
        self.assertIn("# Incident Runbook", payloads[0]["markdown"])
        self.assertEqual(payloads[0]["source_type"], "webhook")

        batch_resp = self.client.post(
            reverse("push-index"),
            {
                "documents": [
                    {
                        "url": "https://feeds.example.com/1",
                        "title": "Feed 1",
                        "markdown": "# Feed 1\n\nRelease notes for v2.",
                        "source_type": "rss",
                    },
                    {
                        "url": "https://feeds.example.com/2",
                        "title": "Feed 2",
                        "content": "Plain text body for sitemap entry.",
                        "source_type": "sitemap",
                    },
                ]
            },
            format="json",
        )
        self.assertEqual(batch_resp.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(batch_resp.json()["accepted"], 2)


class StandaloneIntegrationsTests(SimpleTestCase):
    def test_mcp_server_initialize_list_and_tool_calls(self):
        client = _FakeMalaikaClient()
        server = MalaikaMCPServer(client=client)

        init_resp = server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "malaika-mcp")

        list_resp = server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = {tool["name"] for tool in list_resp["result"]["tools"]}
        self.assertEqual(
            names, {"search", "get_context", "crawl_url", "recrawl_url", "push_document"}
        )

        call_resp = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "get_context",
                    "arguments": {"query": "hybrid search", "max_tokens": 800},
                },
            }
        )
        self.assertFalse(call_resp["result"]["isError"])
        body = json.loads(call_resp["result"]["content"][0]["text"])
        self.assertEqual(body["query"], "hybrid search")

    def test_rag_adapters_langchain_llamaindex_and_open_webui(self):
        client = _FakeMalaikaClient()

        lc_docs = MalaikaRetriever(client=client, max_tokens=1000).invoke("hybrid")
        self.assertEqual(len(lc_docs), 1)
        self.assertEqual(lc_docs[0].metadata["source"], "https://docs.malaika.dev/hybrid")

        li_nodes = MalaikaLlamaIndexRetriever(client=client).retrieve("hybrid")
        self.assertEqual(len(li_nodes), 1)
        self.assertAlmostEqual(li_nodes[0].score, 1.9)

        webui = OpenWebUITools(client=client)
        formatted = webui.get_context("hybrid")
        self.assertIn("Hybrid Search", formatted)
        self.assertIn("https://docs.malaika.dev/hybrid", formatted)
