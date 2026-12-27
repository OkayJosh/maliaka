"""LlamaIndex-compatible retriever adapter backed by Malaika `/api/v1/context/`."""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from integrations.malaika_client import MalaikaClient

try:  # pragma: no cover - optional dependency
    from llama_index.core.schema import NodeWithScore, TextNode
except ImportError:  # pragma: no cover
    NodeWithScore = None  # type: ignore
    TextNode = None  # type: ignore


@dataclass
class MalaikaTextNode:
    text: str
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class MalaikaNodeWithScore:
    node: MalaikaTextNode
    score: float


class MalaikaLlamaIndexRetriever:
    """Drop-in LlamaIndex retriever returning scored citation-ready passages."""

    def __init__(
        self,
        client: Optional[MalaikaClient] = None,
        *,
        max_tokens: int = 2000,
        limit: int = 10,
        mode: str = "hybrid",
        rerank: bool = False,
        include_domains: Optional[List[str]] = None,
        language: Optional[str] = None,
    ):
        self.client = client or MalaikaClient()
        self.max_tokens = max_tokens
        self.limit = limit
        self.mode = mode
        self.rerank = rerank
        self.include_domains = include_domains
        self.language = language

    def retrieve(self, query: str) -> List[Any]:
        payload = self.client.get_context(
            query,
            max_tokens=self.max_tokens,
            limit=self.limit,
            mode=self.mode,
            rerank=self.rerank,
            include_domains=self.include_domains,
            language=self.language,
        )
        results = []
        for passage in payload.get("passages", []):
            metadata = {
                "url": passage.get("url", ""),
                "canonical_url": passage.get("canonical_url", ""),
                "title": passage.get("title", ""),
                "heading_path": passage.get("heading_path", ""),
                "fetched_at": passage.get("fetched_at", ""),
                "content_hash": passage.get("content_hash", ""),
            }
            score = float(passage.get("score") or 0.0)
            if TextNode is not None and NodeWithScore is not None:  # pragma: no cover
                node = TextNode(text=passage.get("markdown", ""), metadata=metadata)
                results.append(NodeWithScore(node=node, score=score))
            else:
                node = MalaikaTextNode(
                    text=passage.get("markdown", ""), metadata=metadata
                )
                results.append(MalaikaNodeWithScore(node=node, score=score))
        return results
