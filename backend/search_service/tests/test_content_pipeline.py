import shutil
import tempfile
from datetime import datetime
from unittest.mock import patch

from django.test import TestCase

from search_service.infrastructure.models import CrawlUrlModel, PageLinkModel
from search_service.ingestion.authority import (
    compute_link_signals,
    record_outgoing_links,
)
from search_service.ingestion.blob_store import FileSystemBlobStore
from search_service.ingestion.chunker import chunk_markdown
from search_service.ingestion.content_extractor import extract_content
from search_service.ingestion.events import ParsedPage, RawFetchRequest, RawFetchedPage
from search_service.ingestion.fetchers import PlaywrightPageFetcher, needs_js_rendering
from search_service.ingestion.quality import (
    compute_simhash,
    hamming_distance,
    score_content_quality,
)
from search_service.ingestion.workers import (
    EnrichmentWorker,
    ParseWorker,
    RawFetchWorker,
)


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
    def is_allowed(self, url: str) -> bool:
        return True

    def crawl_delay(self, url: str):
        return None


class _FakeHttpResp:
    def __init__(self, html: str, status_code: int = 200):
        self.text = html
        self.status_code = status_code
        self.headers = {"Content-Type": "text/html; charset=utf-8"}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _FakeHttpClient:
    def __init__(self, html: str):
        self._html = html

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url, headers=None, timeout=None):
        return _FakeHttpResp(self._html)


class Phase1ContentPipelineTests(TestCase):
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

    # ------------------------------------------------------------------
    # P1-1: Boilerplate removal & clean Markdown + metadata extraction
    # ------------------------------------------------------------------
    def test_extract_content_strips_boilerplate_and_renders_markdown_with_metadata(
        self,
    ):
        html = """
        <html lang="en-US">
          <head>
            <title>Distributed Indexing Architecture</title>
            <link rel="canonical" href="https://docs.malaika.dev/guides/indexing" />
            <meta name="author" content="Ada Lovelace" />
            <meta property="article:published_time" content="2026-12-01T08:00:00Z" />
            <meta property="article:modified_time" content="2026-12-20T10:30:00Z" />
          </head>
          <body>
            <nav><a href="/pricing">Pricing</a><a href="/login">Sign in</a></nav>
            <div class="cookie-banner">We use cookies</div>
            <main>
              <h1>Distributed Indexing</h1>
              <p>Read the <a href="/api/v1">API reference</a> for <strong>exact</strong> details.</p>
              <h2>Pipeline Stages</h2>
              <ul>
                <li>Fetch with politeness</li>
                <li>Parse to Markdown</li>
              </ul>
              <pre><code class="language-python">def index(doc):
    return doc["url"]</code></pre>
              <table>
                <tr><th>Stage</th><th>Topic</th></tr>
                <tr><td>Fetch</td><td>raw_fetched_pages</td></tr>
              </table>
            </main>
            <footer>Copyright 2026</footer>
          </body>
        </html>
        """

        extracted = extract_content(html, "https://www.malaika.dev/guides/indexing?ref=1")

        self.assertEqual(extracted.title, "Distributed Indexing Architecture")
        self.assertEqual(extracted.language, "en")
        self.assertEqual(
            extracted.canonical_url, "https://docs.malaika.dev/guides/indexing"
        )
        self.assertEqual(extracted.domain, "docs.malaika.dev")
        self.assertEqual(extracted.author, "Ada Lovelace")
        self.assertEqual(extracted.published_at, "2026-12-01T08:00:00Z")
        self.assertEqual(extracted.modified_at, "2026-12-20T10:30:00Z")

        # Boilerplate stripped
        self.assertNotIn("We use cookies", extracted.markdown)
        self.assertNotIn("Copyright 2026", extracted.markdown)
        self.assertNotIn("Pricing", extracted.markdown)

        # Structured Markdown preserved
        self.assertIn("# Distributed Indexing", extracted.markdown)
        self.assertIn("## Pipeline Stages", extracted.markdown)
        self.assertIn(
            "[API reference](https://docs.malaika.dev/api/v1)", extracted.markdown
        )
        self.assertIn("**exact**", extracted.markdown)
        self.assertIn("- Fetch with politeness", extracted.markdown)
        self.assertIn("```python\ndef index(doc):", extracted.markdown)
        self.assertIn("| Stage | Topic |", extracted.markdown)
        self.assertIn("| Fetch | raw_fetched_pages |", extracted.markdown)

    # ------------------------------------------------------------------
    # P1-2: Optional Playwright JS-rendering fetch tier
    # ------------------------------------------------------------------
    def test_needs_js_rendering_distinguishes_spa_shells_from_static_pages(self):
        spa_html = (
            '<html><head><title>App</title></head><body>'
            '<div id="root"></div><script src="/bundle.js"></script>'
            "</body></html>"
        )
        static_html = (
            "<html><body><article><h1>Guide</h1>"
            "<p>" + ("Deterministic search retrieval across crawled domains. " * 6) + "</p>"
            "</article></body></html>"
        )
        self.assertTrue(needs_js_rendering(spa_html, "text/html"))
        self.assertFalse(needs_js_rendering(static_html, "text/html"))
        self.assertFalse(needs_js_rendering(spa_html, "application/json"))

    def test_raw_fetch_worker_escalates_spa_shell_to_playwright_tier(self):
        url = "https://spa.example.com/docs"
        CrawlUrlModel.objects.create(url=url, depth=0, status="pending")

        spa_shell = '<html><body><div id="root"></div><script src="/app.js"></script></body></html>'
        rendered_html = (
            "<html><head><title>SPA Docs</title></head>"
            "<body><main><h1>Rendered Content</h1><p>Hydrated by Playwright.</p></main></body></html>"
        )
        rendered_urls = []

        async def _fake_renderer(target_url: str) -> str:
            rendered_urls.append(target_url)
            return rendered_html

        worker = RawFetchWorker(
            concurrency=1,
            timeout=1.0,
            per_domain_delay=0.0,
            robots=_AllowRobots(),
            blob_store=FileSystemBlobStore(self.tmpdir),
            js_fetcher=PlaywrightPageFetcher(renderer=_fake_renderer),
            js_rendering_enabled=True,
        )
        worker.producer = _StubProducer()

        with patch(
            "search_service.ingestion.workers.httpx.AsyncClient",
            lambda *a, **k: _FakeHttpClient(spa_shell),
        ):
            worker.process_batch([RawFetchRequest(url=url, depth=0)])

        self.assertEqual(rendered_urls, [url])
        self.assertEqual(len(worker.producer.published), 1)
        payload = worker.producer.published[0]
        self.assertEqual(payload["headers"].get("X-Malaika-Render-Tier"), "playwright")
        stored = worker.blob_store.read_html(payload["blob_key"])
        self.assertIn("Hydrated by Playwright.", stored)

    # ------------------------------------------------------------------
    # P1-3: Heading-aware passage chunking with exact citation offsets
    # ------------------------------------------------------------------
    def test_chunk_markdown_preserves_headings_code_fences_and_offsets(self):
        long_para = " ".join(f"token{i}" for i in range(180))
        md = (
            "# Malaika Guide\n\n"
            "Introductory overview of sovereign web indexing.\n\n"
            "## Architecture\n\n"
            "```python\n# not a markdown heading\nx = 1\n```\n\n"
            f"{long_para}\n\n"
            "### Storage\n\n"
            "Raw HTML blobs are content-addressed by SHA-256."
        )

        chunks = chunk_markdown(md, target_tokens=120, max_tokens=160)

        self.assertGreaterEqual(len(chunks), 4)
        paths = [c.heading_path for c in chunks]
        self.assertIn("Malaika Guide", paths)
        self.assertIn("Malaika Guide > Architecture", paths)
        self.assertIn("Malaika Guide > Architecture > Storage", paths)
        # Ensure comment inside code fence was not treated as a heading
        self.assertFalse(any("not a markdown heading" in p for p in paths))

        for chunk in chunks:
            self.assertEqual(md[chunk.char_start : chunk.char_end], chunk.text)
            self.assertGreater(chunk.token_count, 0)

    # ------------------------------------------------------------------
    # P1-4: SimHash near-duplicate filtering & content quality scoring
    # ------------------------------------------------------------------
    def test_simhash_detects_near_duplicates_and_distinguishes_unrelated_text(self):
        base = (
            "Sovereign web indexes keep retrieval fresh, verifiable, and independent "
            "from closed search APIs by combining polite crawling with replayable "
            "HTML blob storage and deterministic hybrid search ranking."
        )
        near_dup = (
            "Sovereign web indexes keep retrieval fresh, verifiable, and independent "
            "from closed search APIs by combining polite crawling with replayable "
            "HTML blob storage and deterministic hybrid search ranking today."
        )
        unrelated = (
            "Bakers preheat cast-iron Dutch ovens to 475 degrees Fahrenheit before "
            "scoring naturally leavened sourdough boules with a sharp lame blade."
        )

        h_base = compute_simhash(base)
        h_near = compute_simhash(near_dup)
        h_other = compute_simhash(unrelated)

        self.assertLessEqual(hamming_distance(h_base, h_near), 3)
        self.assertGreater(hamming_distance(h_base, h_other), 10)

    def test_quality_scoring_and_enrichment_filters_thin_spam_and_near_duplicates(self):
        good_text = (
            "Elasticsearch inverted indices narrow millions of crawled web pages "
            "down to high-signal candidate documents within milliseconds. When "
            "paired with structured Markdown extraction and heading-aware chunks, "
            "downstream AI agents receive clean passages with exact provenance "
            "and verifiable timestamps rather than raw navigation boilerplate. "
            "Self-hosted teams also retain full control over crawl schedules, "
            "domain allowlists, freshness SLAs, and replayable HTML archives."
        )
        near_dup_text = good_text + " Updated note."
        thin_text = "Coming soon."
        spam_text = " ".join(["casino bonus free spins buy cheap online"] * 12)

        self.assertGreaterEqual(score_content_quality(good_text).score, 0.8)
        self.assertTrue(score_content_quality(thin_text).is_thin)
        self.assertTrue(score_content_quality(spam_text).is_spam)

        worker = EnrichmentWorker()
        worker.producer = _StubProducer()
        now = datetime.utcnow()
        worker.process_batch(
            [
                ParsedPage(
                    url="https://docs.a.dev/retrieval",
                    title="Retrieval",
                    text=good_text,
                    markdown=f"# Retrieval\n\n{good_text}",
                    language="en",
                    links=[],
                    content_hash="h1",
                    fetched_at=now,
                ),
                ParsedPage(
                    url="https://mirror.b.dev/retrieval-copy",
                    title="Retrieval Copy",
                    text=near_dup_text,
                    markdown=f"# Retrieval Copy\n\n{near_dup_text}",
                    language="en",
                    links=[],
                    content_hash="h2",
                    fetched_at=now,
                ),
                ParsedPage(
                    url="https://thin.example.com/",
                    title="Thin",
                    text=thin_text,
                    markdown=thin_text,
                    language="en",
                    links=[],
                    content_hash="h3",
                    fetched_at=now,
                ),
                ParsedPage(
                    url="https://spam.example.com/",
                    title="Spam",
                    text=spam_text,
                    markdown=spam_text,
                    language="en",
                    links=[],
                    content_hash="h4",
                    fetched_at=now,
                ),
            ]
        )

        # Only the original high-quality page should survive into enriched_documents
        self.assertEqual(len(worker.producer.published), 1)
        doc = worker.producer.published[0]
        self.assertEqual(doc["url"], "https://docs.a.dev/retrieval")
        self.assertTrue(doc["simhash"])
        self.assertGreaterEqual(doc["quality_score"], 0.8)
        self.assertGreaterEqual(len(doc["chunks"]), 1)

    # ------------------------------------------------------------------
    # P1-5: Link-graph backlinks & domain authority population
    # ------------------------------------------------------------------
    def test_parse_and_enrichment_populate_backlinks_and_authority_score(self):
        target_url = "https://target.org/spec"
        # Record incoming links from two distinct external domains via ParseWorker + direct helper
        blob_store = FileSystemBlobStore(self.tmpdir)
        referrer_html = (
            '<html lang="en"><head><title>Referrer 1</title></head>'
            f'<body><main><p>See <a href="{target_url}">the specification</a> for full details.</p></main></body></html>'
        )
        ref_hash, ref_key = blob_store.save_html(referrer_html)
        parse_worker = ParseWorker(blob_store=blob_store)
        parse_worker.producer = _StubProducer()
        parse_worker.process_batch(
            [
                RawFetchedPage(
                    url="https://alpha.example.com/post",
                    blob_key=ref_key,
                    content_hash=ref_hash,
                    fetched_at=datetime.utcnow(),
                )
            ]
        )
        record_outgoing_links("https://beta.example.net/guide", [target_url])

        self.assertEqual(PageLinkModel.objects.filter(target_url=target_url).count(), 2)
        signals = compute_link_signals(target_url)
        self.assertEqual(signals.referring_domains, 2)
        self.assertGreater(signals.authority_score, 0.0)
        self.assertIn("https://alpha.example.com/post", signals.backlinks)
        self.assertIn("https://beta.example.net/guide", signals.backlinks)

        # EnrichmentWorker attaches populated backlinks & authority_score to the target doc
        enrich_worker = EnrichmentWorker()
        enrich_worker.producer = _StubProducer()
        body = (
            "The open specification defines canonical URL normalization, "
            "deterministic passage chunking, boilerplate-stripped Markdown "
            "extraction, and verifiable provenance metadata for self-hosted "
            "search engines serving AI retrieval pipelines across engineering "
            "documentation, regulatory filings, and continuously updated domain "
            "indices with strict freshness guarantees."
        )
        enrich_worker.process_batch(
            [
                ParsedPage(
                    url=target_url,
                    canonical_url=target_url,
                    domain="target.org",
                    title="Open Spec",
                    text=body,
                    markdown=f"# Open Spec\n\n{body}",
                    language="en",
                    links=[],
                    content_hash="spec_hash",
                    fetched_at=datetime.utcnow(),
                )
            ]
        )

        self.assertEqual(len(enrich_worker.producer.published), 1)
        published = enrich_worker.producer.published[0]
        self.assertEqual(len(published["backlinks"]), 2)
        self.assertGreater(published["authority_score"], 0.0)
