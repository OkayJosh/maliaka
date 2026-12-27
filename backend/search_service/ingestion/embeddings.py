import hashlib
import logging
import math
import re
from typing import List, Optional, Protocol

from django.conf import settings
import httpx

LOG = logging.getLogger(__name__)
_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")


class EmbeddingProvider(Protocol):
    """Pluggable embedding generator for hybrid semantic + lexical retrieval."""

    dimensions: int

    def embed(self, text: str) -> List[float]:
        ...


class HashEmbeddingProvider:
    """
    Deterministic, zero-dependency L2-normalized feature-hashing embedder.

    Produces cosine-comparable dense vectors locally so hybrid search and kNN
    pipelines run out-of-the-box without requiring external API keys or model
    downloads. Swap for `OpenAICompatibleEmbeddingProvider` (TEI/Ollama/OpenAI)
    in production for neural semantic embeddings.
    """

    def __init__(self, dimensions: int = 384):
        if dimensions <= 0:
            raise ValueError("dimensions must be positive")
        self.dimensions = dimensions

    def embed(self, text: str) -> List[float]:
        tokens = _TOKEN_RE.findall((text or "").lower())
        vector = [0.0] * self.dimensions
        if not tokens:
            return vector

        # Unigrams + bigrams preserve short phrase context in hashed space.
        features = list(tokens)
        if len(tokens) >= 2:
            features.extend(
                f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)
            )

        for feat in features:
            digest = hashlib.sha256(feat.encode("utf-8")).digest()
            bucket = int.from_bytes(digest[:4], "big") % self.dimensions
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vector[bucket] += sign

        norm = math.sqrt(sum(v * v for v in vector))
        if norm > 0.0:
            vector = [round(v / norm, 6) for v in vector]
        return vector


class OpenAICompatibleEmbeddingProvider:
    """HTTP embedding provider compatible with OpenAI, Ollama, vLLM, and TEI."""

    def __init__(
        self,
        api_url: str,
        model: str,
        dimensions: int = 384,
        api_key: str = "",
        timeout: float = 15.0,
        client: Optional[httpx.Client] = None,
    ):
        self.api_url = api_url.rstrip("/")
        self.model = model
        self.dimensions = dimensions
        self.api_key = api_key
        self.timeout = timeout
        self._client = client

    def embed(self, text: str) -> List[float]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload = {"model": self.model, "input": text[:8000]}
        if self._client is not None:
            resp = self._client.post(
                self.api_url, json=payload, headers=headers, timeout=self.timeout
            )
        else:
            resp = httpx.post(
                self.api_url, json=payload, headers=headers, timeout=self.timeout
            )
        resp.raise_for_status()
        data = resp.json()
        embedding = data["data"][0]["embedding"]
        return [float(x) for x in embedding]


def build_embedding_provider() -> Optional[EmbeddingProvider]:
    """Instantiate the configured embedding provider from Django settings."""
    provider = str(getattr(settings, "EMBEDDING_PROVIDER", "hash")).lower().strip()
    dims = int(getattr(settings, "EMBEDDING_DIMENSIONS", 384))
    if provider in {"none", "disabled", ""}:
        return None
    if provider == "hash":
        return HashEmbeddingProvider(dimensions=dims)
    if provider in {"openai", "http"}:
        api_url = str(getattr(settings, "EMBEDDING_API_URL", "")).strip()
        model = str(
            getattr(settings, "EMBEDDING_MODEL", "text-embedding-3-small")
        ).strip()
        if not api_url:
            LOG.warning(
                "EMBEDDING_PROVIDER=%s configured without EMBEDDING_API_URL; falling back to hash",
                provider,
            )
            return HashEmbeddingProvider(dimensions=dims)
        return OpenAICompatibleEmbeddingProvider(
            api_url=api_url,
            model=model,
            dimensions=dims,
            api_key=str(getattr(settings, "EMBEDDING_API_KEY", "")),
        )
    raise ValueError(f"Unsupported EMBEDDING_PROVIDER: {provider}")
