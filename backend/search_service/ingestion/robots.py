import logging
from typing import Dict, Optional
from urllib import robotparser
from urllib.parse import urlsplit

import requests

LOG = logging.getLogger(__name__)


class RobotsCache:
    """Caches robots.txt directives and crawl-delay per origin."""

    def __init__(
        self,
        user_agent: str = "web-search-mvp-crawler/1.0",
        timeout: float = 5.0,
        session: requests.Session | None = None,
    ):
        self.user_agent = user_agent
        self.timeout = timeout
        self._session = session or requests.Session()
        self._cache: Dict[str, robotparser.RobotFileParser] = {}

    def _get_parser(self, url: str) -> Optional[robotparser.RobotFileParser]:
        parsed = urlsplit(url)
        if not parsed.scheme or not parsed.netloc:
            return None
        origin = f"{parsed.scheme}://{parsed.netloc}"
        parser = self._cache.get(origin)
        if parser is None:
            parser = self._build_parser(origin)
            self._cache[origin] = parser
        return parser

    def is_allowed(self, url: str) -> bool:
        parser = self._get_parser(url)
        if parser is None:
            return False
        allowed = parser.can_fetch(self.user_agent, url)
        LOG.debug(
            "Robots check user_agent=%s url=%s allowed=%s",
            self.user_agent,
            url,
            allowed,
        )
        return allowed

    def crawl_delay(self, url: str) -> Optional[float]:
        parser = self._get_parser(url)
        if parser is None:
            return None
        delay = parser.crawl_delay(self.user_agent)
        if delay is None:
            return None
        try:
            return max(0.0, float(delay))
        except (TypeError, ValueError):
            return None

    def _build_parser(self, origin: str) -> robotparser.RobotFileParser:
        robots_url = f"{origin.rstrip('/')}/robots.txt"
        parser = robotparser.RobotFileParser()
        parser.set_url(robots_url)
        try:
            resp = self._session.get(
                robots_url,
                timeout=self.timeout,
                headers={"User-Agent": self.user_agent},
            )
            if resp.status_code == 200:
                parser.parse(resp.text.splitlines())
            else:
                parser.parse(["User-agent: *", "Disallow:"])
        except requests.RequestException as exc:
            LOG.debug(
                "Falling back to permissive robots rules for %s (%s)", origin, exc
            )
            parser.parse(["User-agent: *", "Disallow:"])
        return parser
