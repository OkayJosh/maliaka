from datetime import datetime

from django.test import SimpleTestCase

from types import SimpleNamespace

from search_service.ingestion.entities import CrawlConfig, FetchedPage
from search_service.ingestion.frontier import DjangoCrawlFrontier, FrontierConfig
from search_service.ingestion.page_discovery import PageDiscoveryCrawler
from search_service.ingestion.publishers import InMemoryDocumentEventPublisher


class _FakeFetcher:
    def __init__(self, responses):
        self._responses = responses

    def fetch(self, url: str) -> FetchedPage:
        html = self._responses[url]
        return FetchedPage(
            url=url,
            html=html,
            content_type="text/html",
            fetched_at=datetime.utcnow(),
        )


class _AllowRobots:
    def is_allowed(self, url: str) -> bool:
        return True


class _SelectiveRobots:
    def __init__(self, blocked_suffix: str):
        self.blocked_suffix = blocked_suffix

    def is_allowed(self, url: str) -> bool:
        return not url.endswith(self.blocked_suffix)


class PageDiscoveryCrawlerTests(SimpleTestCase):
    def test_crawler_discovers_and_publishes_documents(self):
        publisher = InMemoryDocumentEventPublisher()
        fetcher = _FakeFetcher(
            {
                "https://example.com/": '<html lang="en"><head><title>Home</title></head>'
                '<body><p>Welcome</p><a href="/about">About</a></body></html>',
                "https://example.com/about": "<html><head><title>About</title></head><body>About page.</body></html>",
            }
        )
        crawler = PageDiscoveryCrawler(
            publisher=publisher,
            config=CrawlConfig(max_depth=1, max_pages=5, same_domain_only=True),
            fetcher=fetcher,
            robots_policy=_AllowRobots(),
        )

        result = crawler.discover(["https://example.com/"])

        self.assertEqual(len(result.events), 2)
        self.assertEqual(publisher.events[0].title, "Home")
        self.assertEqual(publisher.events[0].language, "en")
        self.assertEqual(publisher.events[1].url, "https://example.com/about")
        self.assertEqual(len(result.discovered_links), 1)

    def test_crawler_respects_robots_rules(self):
        publisher = InMemoryDocumentEventPublisher()
        fetcher = _FakeFetcher(
            {
                "https://example.com/": "<html><head><title>Home</title></head>"
                '<body><a href="/secret">Secret</a></body></html>',
            }
        )

        crawler = PageDiscoveryCrawler(
            publisher=publisher,
            config=CrawlConfig(max_depth=2, max_pages=5, same_domain_only=True),
            fetcher=fetcher,
            robots_policy=_SelectiveRobots(blocked_suffix="/secret"),
        )

        result = crawler.discover(["https://example.com/"])

        self.assertEqual(len(result.events), 1)
        self.assertEqual(result.events[0].url, "https://example.com/")
        skipped = [p for p in result.processed_urls if p.status == "skipped"]
        self.assertTrue(skipped)

    def test_crawler_honors_page_budget(self):
        publisher = InMemoryDocumentEventPublisher()
        fetcher = _FakeFetcher(
            {
                "https://example.com/": "<html><head><title>Home</title></head>"
                '<body><a href="/one">One</a><a href="/two">Two</a></body></html>',
                "https://example.com/one": "<html><head><title>One</title></head><body>One</body></html>",
                "https://example.com/two": "<html><head><title>Two</title></head><body>Two</body></html>",
            }
        )

        crawler = PageDiscoveryCrawler(
            publisher=publisher,
            config=CrawlConfig(max_depth=2, max_pages=1),
            fetcher=fetcher,
            robots_policy=_AllowRobots(),
        )

        result = crawler.discover(["https://example.com/"])

        self.assertEqual(len(result.events), 1)
        self.assertEqual(result.events[0].url, "https://example.com/")

    def test_crawler_discovers_relative_and_external_links(self):
        publisher = InMemoryDocumentEventPublisher()
        fetcher = _FakeFetcher(
            {
                "https://example.com/": "<html><head><title>Home</title></head>"
                "<body>"
                '<a href="/about">About</a>'
                '<a href="blog">Blog</a>'
                '<a href="external.com/page">External</a>'
                '<a href="//cdn.example.net/asset">Cdn</a>'
                "</body></html>",
                "https://example.com/about": "<html><head><title>About</title></head><body>About page.</body></html>",
                "https://example.com/blog": "<html><head><title>Blog</title></head><body>Blog page.</body></html>",
                "https://external.com/page": "<html><head><title>Ext</title></head><body>External page.</body></html>",
                "https://cdn.example.net/asset": "<html><head><title>Cdn</title></head><body>Asset.</body></html>",
            }
        )

        crawler = PageDiscoveryCrawler(
            publisher=publisher,
            config=CrawlConfig(max_depth=1, max_pages=5, same_domain_only=False),
            fetcher=fetcher,
            robots_policy=_AllowRobots(),
        )

        result = crawler.discover(["https://example.com/"])

        discovered = {link.url for link in result.discovered_links}
        self.assertIn("https://example.com/about", discovered)
        self.assertIn("https://example.com/blog", discovered)
        self.assertIn("https://external.com/page", discovered)
        self.assertIn("https://cdn.example.net/asset", discovered)

    def test_crawler_limits_per_domain(self):
        publisher = InMemoryDocumentEventPublisher()
        fetcher = _FakeFetcher(
            {
                "https://example.com/": "<html><head><title>Home</title></head>"
                "<body>"
                '<a href="https://example.com/a">A</a>'
                '<a href="https://other.com/home">Other</a>'
                "</body></html>",
                "https://example.com/a": "<html><head><title>A</title></head><body>A page.</body></html>",
                "https://other.com/home": "<html><head><title>Other</title></head><body>Other home.</body></html>",
            }
        )

        crawler = PageDiscoveryCrawler(
            publisher=publisher,
            config=CrawlConfig(
                max_depth=2, max_pages=5, max_pages_per_domain=1, same_domain_only=False
            ),
            fetcher=fetcher,
            robots_policy=_AllowRobots(),
        )

        result = crawler.discover(["https://example.com/"])

        event_urls = {event.url for event in result.events}
        self.assertIn("https://example.com/", event_urls)
        self.assertIn("https://other.com/home", event_urls)
        self.assertNotIn("https://example.com/a", event_urls)

    def test_frontier_round_robin_diversifies_domains(self):
        frontier = DjangoCrawlFrontier(FrontierConfig(max_pages_per_domain=1))
        urls = [
            SimpleNamespace(url="https://a.com/1"),
            SimpleNamespace(url="https://a.com/2"),
            SimpleNamespace(url="https://b.com/1"),
            SimpleNamespace(url="https://c.com/1"),
        ]

        selected = frontier._round_robin_by_domain(urls, limit=3)
        selected_domains = {frontier._domain(obj.url) for obj in selected}
        self.assertEqual(len(selected), 3)
        self.assertEqual(selected_domains, {"a.com", "b.com", "c.com"})
