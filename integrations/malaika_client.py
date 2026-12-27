import os
from typing import Any, Dict, List, Optional

import httpx


class MalaikaClient:
    """Thin REST client for Malaika's `/api/v1/` endpoints."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_token: Optional[str] = None,
        timeout: float = 15.0,
        client: Optional[httpx.Client] = None,
    ):
        self.base_url = (
            base_url or os.environ.get("MALAIKA_BASE_URL", "http://localhost:8000")
        ).rstrip("/")
        self.api_token = (
            api_token
            if api_token is not None
            else os.environ.get("MALAIKA_API_TOKEN", "dev-api-token")
        )
        self.timeout = timeout
        self._client = client

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_token:
            headers["Authorization"] = f"Bearer {self.api_token}"
        return headers

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/api/v1/{path.lstrip('/')}"
        clean_params = {
            k: v for k, v in (params or {}).items() if v is not None and v != ""
        }
        if self._client is not None:
            resp = self._client.request(
                method,
                url,
                params=clean_params or None,
                json=json_body,
                headers=self._headers(),
                timeout=self.timeout,
            )
        else:
            resp = httpx.request(
                method,
                url,
                params=clean_params or None,
                json=json_body,
                headers=self._headers(),
                timeout=self.timeout,
            )
        resp.raise_for_status()
        return resp.json()

    def search(
        self,
        query: str,
        *,
        page: int = 1,
        page_size: int = 10,
        mode: str = "hybrid",
        rerank: bool = False,
        include_domains: Optional[List[str]] = None,
        exclude_domains: Optional[List[str]] = None,
        language: Optional[str] = None,
        published_after: Optional[str] = None,
        indexed_after: Optional[str] = None,
        source_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        return self._request(
            "GET",
            "/search/",
            params={
                "q": query,
                "page": page,
                "page_size": page_size,
                "mode": mode,
                "rerank": str(rerank).lower(),
                "include_domains": ",".join(include_domains or []),
                "exclude_domains": ",".join(exclude_domains or []),
                "language": language,
                "published_after": published_after,
                "indexed_after": indexed_after,
                "source_type": source_type,
            },
        )

    def get_context(
        self,
        query: str,
        *,
        max_tokens: int = 2000,
        limit: int = 10,
        mode: str = "hybrid",
        rerank: bool = False,
        include_domains: Optional[List[str]] = None,
        exclude_domains: Optional[List[str]] = None,
        language: Optional[str] = None,
        published_after: Optional[str] = None,
        indexed_after: Optional[str] = None,
        source_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        return self._request(
            "GET",
            "/context/",
            params={
                "q": query,
                "max_tokens": max_tokens,
                "limit": limit,
                "mode": mode,
                "rerank": str(rerank).lower(),
                "include_domains": ",".join(include_domains or []),
                "exclude_domains": ",".join(exclude_domains or []),
                "language": language,
                "published_after": published_after,
                "indexed_after": indexed_after,
                "source_type": source_type,
            },
        )

    def crawl_url(self, url: str) -> Dict[str, Any]:
        return self._request("POST", "/crawl-requests/", json_body={"url": url})

    def recrawl_url(self, url: str) -> Dict[str, Any]:
        return self._request("POST", "/recrawl-requests/", json_body={"url": url})

    def push_documents(self, documents: List[Dict[str, Any]]) -> Dict[str, Any]:
        return self._request("POST", "/index/", json_body={"documents": documents})
