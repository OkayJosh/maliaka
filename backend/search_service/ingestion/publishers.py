import json
import logging
from dataclasses import asdict
from typing import Any, Dict, List, Optional, Protocol

try:  # pragma: no cover - optional dependency
    from kafka import KafkaProducer
    from kafka.errors import KafkaError
except ImportError:  # pragma: no cover - optional dependency
    KafkaProducer = None  # type: ignore
    KafkaError = Exception  # type: ignore

from search_service.ingestion.entities import DocumentEvent

LOG = logging.getLogger(__name__)


class DocumentEventPublisher(Protocol):
    """Protocol for persisting document ingestion events."""

    def publish(self, event: DocumentEvent) -> None:
        raise NotImplementedError


class KafkaJSONPublisher:
    """
    Generic JSON publisher with DLQ support.

    This is reused across pipeline stages so each stage remains decoupled and
    can publish to its own topic without duplicating wiring.
    """

    def __init__(
        self,
        bootstrap_servers: str,
        topic: str,
        client_id: str,
        linger_ms: int = 50,
        acks: str | int = 1,
        dlq_topic: str | None = None,
    ):
        if KafkaProducer is None:
            raise RuntimeError("kafka-python must be installed to use Kafka producers")
        if isinstance(acks, str) and acks.isdigit():
            acks = int(acks)
        self.bootstrap_servers = bootstrap_servers
        self.topic = topic
        self.dlq_topic = dlq_topic
        self._producer: Optional[KafkaProducer] = None
        self._producer_args = {
            "bootstrap_servers": bootstrap_servers,
            "client_id": client_id,
            "linger_ms": linger_ms,
            "retries": 3,
            "acks": acks,
            "value_serializer": lambda payload: json.dumps(payload).encode("utf-8"),
        }

    def _get_producer(self) -> KafkaProducer:
        if self._producer is None:
            self._producer = KafkaProducer(**self._producer_args)
        return self._producer

    def publish(self, payload: Dict[str, Any]) -> None:
        try:
            self._get_producer().send(self.topic, value=payload)
        except KafkaError:
            LOG.exception("Failed to publish payload to topic=%s", self.topic)
            self.publish_dlq(payload)

    def publish_dlq(self, payload: Dict[str, Any]) -> None:
        if not self.dlq_topic:
            return
        try:
            self._get_producer().send(self.dlq_topic, value=payload)
        except KafkaError:
            LOG.exception("Failed to publish payload to dlq=%s", self.dlq_topic)

    def close(self) -> None:
        producer = self._producer
        if producer:
            producer.flush()
            producer.close()
            self._producer = None


class KafkaDocumentEventPublisher:
    """Kafka-backed publisher for document discovery events."""

    def __init__(
        self,
        bootstrap_servers: str,
        topic: str,
        client_id: str = "web-search-ingestion",
        linger_ms: int = 50,
        acks: str | int = 1,
    ):
        if KafkaProducer is None:
            raise RuntimeError(
                "kafka-python must be installed to use KafkaDocumentEventPublisher"
            )
        self.bootstrap_servers = bootstrap_servers
        self.topic = topic
        self.client_id = client_id
        self.linger_ms = linger_ms
        # kafka-python expects int for numeric ack levels; coerce any numeric strings to avoid struct pack errors
        if isinstance(acks, str) and acks.isdigit():
            self.acks = int(acks)
        else:
            self.acks = acks
        self._producer: Optional[KafkaProducer] = None

    def _get_producer(self) -> KafkaProducer:
        if self._producer is None:
            self._producer = KafkaProducer(
                bootstrap_servers=self.bootstrap_servers,
                client_id=self.client_id,
                linger_ms=self.linger_ms,
                retries=3,
                acks=self.acks,
                value_serializer=lambda payload: json.dumps(payload).encode("utf-8"),
            )
        return self._producer

    def publish(self, event: DocumentEvent) -> None:
        payload = self._serialize_event(event)
        try:
            future = self._get_producer().send(self.topic, value=payload)
            future.add_errback(self._on_send_error, payload)
        except KafkaError:
            LOG.exception("Failed to publish document event for url=%s", event.url)

    def close(self) -> None:
        producer = self._producer
        if producer:
            producer.flush()
            producer.close()
            self._producer = None

    @staticmethod
    def _serialize_event(event: DocumentEvent) -> dict:
        data = asdict(event)
        data["discovered_at"] = event.discovered_at.isoformat()
        return data

    @staticmethod
    def _on_send_error(exc: BaseException, payload: dict) -> None:
        LOG.error("Kafka send failure payload=%s exc=%s", payload.get("url"), exc)


class InMemoryDocumentEventPublisher:
    """Utility publisher that stores events in memory, intended for tests."""

    def __init__(self):
        self.events: List[DocumentEvent] = []

    def publish(self, event: DocumentEvent) -> None:
        self.events.append(event)

    def close(self) -> None:
        return
