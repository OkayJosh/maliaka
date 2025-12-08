import json
import logging
from datetime import datetime
from typing import Callable, Protocol

from search_service.ingestion.entities import DocumentEvent

try:  # pragma: no cover - optional dependency
    from kafka import KafkaConsumer
except ImportError:  # pragma: no cover - optional dependency
    KafkaConsumer = None  # type: ignore

LOG = logging.getLogger(__name__)


class DocumentEventConsumer(Protocol):
    """Protocol abstraction for consuming document events from a stream."""

    def consume(self, handler: Callable[[DocumentEvent], None]) -> None:
        raise NotImplementedError


class KafkaDocumentEventConsumer:
    """Kafka-backed consumer that converts JSON payloads into DocumentEvent objects."""

    def __init__(
        self,
        bootstrap_servers: str,
        topic: str,
        group_id: str,
        client_id: str = "web-search-consumer",
        auto_offset_reset: str = "latest",
    ):
        if KafkaConsumer is None:
            raise RuntimeError(
                "kafka-python must be installed to use KafkaDocumentEventConsumer"
            )
        self.topic = topic
        self._consumer = KafkaConsumer(
            topic,
            bootstrap_servers=bootstrap_servers,
            group_id=group_id,
            client_id=client_id,
            auto_offset_reset=auto_offset_reset,
            enable_auto_commit=True,
            value_deserializer=lambda payload: json.loads(payload.decode("utf-8")),
        )

    def consume(self, handler: Callable[[DocumentEvent], None]) -> None:
        try:
            for message in self._consumer:
                payload = message.value
                try:
                    event = self._deserialize_event(payload)
                except Exception:
                    LOG.exception(
                        "Discarding invalid document event payload: %s", payload
                    )
                    continue
                try:
                    handler(event)
                except StopIteration:
                    break
        finally:
            self._consumer.close()

    @staticmethod
    def _deserialize_event(payload: dict) -> DocumentEvent:
        discovered_at = payload.get("discovered_at")
        discovered = (
            datetime.fromisoformat(discovered_at)
            if discovered_at
            else datetime.utcnow()
        )
        return DocumentEvent(
            url=payload["url"],
            title=payload.get("title", ""),
            content=payload.get("content", ""),
            language=payload.get("language", "und"),
            discovered_at=discovered,
            source=payload.get("source", "crawler"),
        )
