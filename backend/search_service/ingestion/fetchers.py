import asyncio
from datetime import datetime
import inspect
import logging
import re
from typing import Any, Callable, Optional, Protocol

from bs4 import BeautifulSoup
import requests

from search_service.ingestion.entities import FetchedPage

LOG = logging.getLogger(__name__)

_SPA_ROOT_IDS = {"root", "app", "__next", "__nuxt", "svelte", "gatsby-focus-wrapper"}
_NOSCRIPT_JS_RE = re.compile(
    r"(enable|turn on|requires?)\s+javascript", re.IGNORECASE
)


def needs_js_rendering(
    html: str,
    content_type: str = "text/html",
    min_text_chars: int = 120,
) -> bool:
    """
    Heuristic to detect SPA shells or empty-body HTML pages that require a
    headless browser tier instead of static HTTP fetching.
    """
    normalized_ct = (content_type or "").split(";")[0].strip().lower()
    if normalized_ct and normalized_ct not in {"text/html", "application/xhtml+xml"}:
        return False
    if not html or not html.strip():
        return True

    soup = BeautifulSoup(html, "html.parser")
    has_scripts = bool(soup.find("script"))
    noscript_requires_js = any(
        _NOSCRIPT_JS_RE.search(tag.get_text(" ", strip=True))
        for tag in soup.find_all("noscript")
    )

    has_spa_shell = False
    for tag in soup.find_all(attrs={"id": True}):
        if str(tag.get("id", "")).strip() in _SPA_ROOT_IDS:
            if not tag.get_text(strip=True):
                has_spa_shell = True
                break
    if not has_spa_shell and soup.find(attrs={"data-reactroot": True}):
        has_spa_shell = True

    for tag in soup.find_all(["script", "style", "noscript", "template"]):
        tag.decompose()
    visible_text = soup.get_text(" ", strip=True)

    if len(visible_text) >= min_text_chars:
        return False
    if has_spa_shell or noscript_requires_js:
        return True
    return has_scripts and len(visible_text) < min(60, min_text_chars)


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


class PlaywrightPageFetcher:
    """
    Optional JS-rendering fetch tier powered by Playwright.

    Kept lazy so static httpx workers incur zero browser overhead unless a page
    triggers `needs_js_rendering` and JS rendering is enabled.
    """

    def __init__(
        self,
        timeout_ms: int = 15_000,
        user_agent: str = "web-search-mvp-crawler/1.0",
        wait_until: str = "networkidle",
        renderer: Optional[Callable[[str], Any]] = None,
    ):
        self.timeout_ms = timeout_ms
        self.user_agent = user_agent
        self.wait_until = wait_until
        self._renderer = renderer

    async def fetch_html(self, url: str) -> str:
        if self._renderer is not None:
            result = self._renderer(url)
            if inspect.isawaitable(result):
                return str(await result)
            return str(result)

        try:
            from playwright.async_api import async_playwright  # type: ignore
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise RuntimeError(
                "playwright must be installed to enable CRAWLER_JS_RENDERING_ENABLED"
            ) from exc

        async with async_playwright() as p:  # pragma: no cover - requires browser
            browser = await p.chromium.launch(headless=True)
            try:
                context = await browser.new_context(user_agent=self.user_agent)
                page = await context.new_page()
                await page.goto(
                    url,
                    wait_until=self.wait_until,
                    timeout=self.timeout_ms,
                )
                return await page.content()
            finally:
                await browser.close()

    def fetch(self, url: str) -> FetchedPage:
        html = asyncio.run(self.fetch_html(url))
        return FetchedPage(
            url=url,
            html=html,
            content_type="text/html",
            fetched_at=datetime.utcnow(),
        )
