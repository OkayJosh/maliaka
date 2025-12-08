from datetime import datetime
from unittest.mock import patch

from django.core.management import call_command
from django.test import SimpleTestCase

from search_service.ingestion.entities import DocumentEvent


class ConsumeDocumentEventsCommandTests(SimpleTestCase):
    @patch(
        "search_service.management.commands.consume_document_events.create_or_update_document"
    )
    @patch(
        "search_service.management.commands.consume_document_events.KafkaDocumentEventConsumer"
    )
    def test_command_persists_events(self, mock_consumer_cls, mock_create_document):
        consumer_instance = mock_consumer_cls.return_value

        def _consume(handler):
            handler(
                DocumentEvent(
                    url="https://example.com",
                    title="Example",
                    content="Example content",
                    language="en",
                    discovered_at=datetime.utcnow(),
                )
            )

        consumer_instance.consume.side_effect = _consume

        call_command("consume_document_events")

        mock_consumer_cls.assert_called_once()
        mock_create_document.assert_called_once_with(
            url="https://example.com",
            title="Example",
            content="Example content",
            language="en",
        )
