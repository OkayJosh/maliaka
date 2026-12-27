"""LangChain-compatible retriever adapter backed by Malaika `/api/v1/context/`."""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from integrations.malaika_client import MalaikaClient

try:  # pragma: no cover - optional dependency
    from langchain_core.documents import Document as LangChainDocument
except ImportError:  # pragma: no cover
    LangChainDocument = None  # type: ignore


@dataclass
class MalaikaDocument:
    """Fallback LangChain-shaped Document when langchain-core is not installed."""

    page_content: str
    metadata: Dict[str, Any] = field(default_factory=dict)


class MalaikaRetriever:
    """
    Drop-in retriever for LangChain pipelines using Malaika's token-budgeted
    `/api/v1/context/` endpoint.
    """

    def __init__(
        self,
        client: Optional[MalaikaClient] = None,
        *,
        max_tokens: int = 2000,
        limit: int = 10,
        mode: str = "hybrid",
        rerank: bool = False,
        include_domains: Optional[List[str]] = None,
        exclude_domains: Optional[List[str]] = None,
        language: Optional[str] = None,
    ):
        self.client = client or MalaikaClient()
        self.max_tokens = max_tokens
        self.limit = limit
        self.mode = mode
        self.rerank = rerank
        self.include_domains = include_domains
        self.exclude_domains = exclude_domains
        self.language = language

    def invoke(self, query: str) -> List[Any]:
        return self.get_relevant_documents(query)

    def get_relevant_documents(self, query: str) -> List[Any]:
        payload = self.client.get_context(
            query,
            max_tokens=self.max_tokens,
            limit=self.limit,
            mode=self.mode,
            rerank=self.rerank,
            include_domains=self.include_domains,
            exclude_domains=self.exclude_domains,
            language=self.language,
        )
        doc_cls = LangChainDocument or MalaikaDocument
        docs = []
        for passage in payload.get("passages", []):
            metadata = {
                "source": passage.get("url", ""),
                "canonical_url": passage.get("canonical_url", ""),
                "domain": passage.get("domain", ""),
                "title": passage.get("title", ""),
                "heading_path": passage.get("heading_path", ""),
                "char_start": passage.get("char_start", 0),
                "char_end": passage.get("char_end", 0),
                "score": passage.get("score", 0.0),
                "fetched_at": passage.get("fetched_at", ""),
                "content_hash": passage.get("content_hash", ""),
            }
            docs.append(
                doc_cls(page_content=passage.get("markdown", ""), metadata=metadata)
            )
        return docs
