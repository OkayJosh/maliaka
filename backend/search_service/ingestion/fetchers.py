from datetime import datetime
import logging
from typing import Optional, Protocol

import requests

from search_service.ingestion.entities import FetchedPage

LOG = logging.getLogger(__name__)


class PageFetcher(Protocol):
    """Protocol for fetching raw HTML pages."""

    def fetch(self, url: str) -> FetchedPage:
        raise NotImplementedError


class RequestsPageFetcher:
    """Requests-based implementation of the PageFetcher protocol."""

    def __init__(
        self,
        timeout: float = 10.0,
        session: Optional[requests.Session] = None,
        user_agent: str = "web-search-mvp-crawler/1.0",
    ):
        self.timeout = timeout
        self.user_agent = user_agent
        self._session = session or requests.Session()

    def fetch(self, url: str) -> FetchedPage:
        LOG.debug("Fetching url=%s", url)
        resp = self._session.get(
            url,
            timeout=self.timeout,
            headers={"User-Agent": self.user_agent},
        )
        resp.raise_for_status()
        content_type = (
            resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
        )
        return FetchedPage(
            url=url,
            html=resp.text,
            content_type=content_type,
            fetched_at=datetime.utcnow(),
        )
