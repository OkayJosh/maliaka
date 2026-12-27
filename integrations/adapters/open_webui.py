"""
Open WebUI Tool adapter for Malaika (drop-in self-hosted alternative to SearXNG/Tavily).

Import this file into Open WebUI -> Workspace -> Tools and configure the Valves.
"""

from dataclasses import dataclass
import json
from typing import Optional

from integrations.malaika_client import MalaikaClient


class Tools:
    @dataclass
    class Valves:
        MALAIKA_BASE_URL: str = "http://localhost:8000"
        MALAIKA_API_TOKEN: str = "dev-api-token"
        DEFAULT_MAX_TOKENS: int = 2000
        DEFAULT_MODE: str = "hybrid"

    def __init__(self, client: Optional[MalaikaClient] = None):
        self.valves = self.Valves()
        self._client = client

    def _get_client(self) -> MalaikaClient:
        if self._client is not None:
            return self._client
        return MalaikaClient(
            base_url=self.valves.MALAIKA_BASE_URL,
            api_token=self.valves.MALAIKA_API_TOKEN,
        )

    def search_web(self, query: str, limit: int = 5) -> str:
        """Search your self-hosted Malaika web index and return cited results as JSON."""
        data = self._get_client().search(
            query,
            page=1,
            page_size=limit,
            mode=self.valves.DEFAULT_MODE,
        )
        return json.dumps(data, indent=2)

    def get_context(self, query: str, max_tokens: Optional[int] = None) -> str:
        """Retrieve token-budgeted Markdown passages with provenance citations."""
        data = self._get_client().get_context(
            query,
            max_tokens=max_tokens or self.valves.DEFAULT_MAX_TOKENS,
            mode=self.valves.DEFAULT_MODE,
        )
        lines = []
        for idx, passage in enumerate(data.get("passages", []), start=1):
            lines.append(
                f"[{idx}] {passage.get('title')} ({passage.get('url')})\n"
                f"{passage.get('markdown', '')}"
            )
        return "\n\n---\n\n".join(lines) if lines else "No matching context found."
