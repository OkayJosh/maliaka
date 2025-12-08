from django.test import TestCase

from search_service.ingestion.frontier import DjangoCrawlFrontier
from search_service.infrastructure.models import CrawlUrlModel


class DjangoCrawlFrontierTests(TestCase):
    def setUp(self):
        self.frontier = DjangoCrawlFrontier()

    def test_seed_urls_requeued_when_previously_processed(self):
        url = "https://example.com/"
        CrawlUrlModel.objects.create(
            url=url, depth=2, status="completed", error_message="oops"
        )

        self.frontier.ensure_seed_urls([url])

        obj = CrawlUrlModel.objects.get(url=url)
        self.assertEqual(obj.depth, 0)
        self.assertEqual(obj.status, "pending")
        self.assertEqual(obj.error_message, "")

    def test_seed_urls_created_when_missing(self):
        url = "https://foo.example.com/"

        self.frontier.ensure_seed_urls([url])

        obj = CrawlUrlModel.objects.get(url=url)
        self.assertEqual(obj.depth, 0)
        self.assertEqual(obj.status, "pending")
