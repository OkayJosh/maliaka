"""
Standalone stdio MCP server for Malaika (decoupled from backend runtime code).

Exposes `search`, `get_context`, `crawl_url`, `recrawl_url`, and `push_document`
over JSON-RPC 2.0 stdio so Claude Desktop, Cursor, Antigravity, or any MCP
client can query and refresh a self-hosted Malaika index.
"""

import json
import sys
from typing import Any, Dict, List, Optional

from integrations.malaika_client import MalaikaClient

SERVER_INFO = {"name": "malaika-mcp", "version": "0.2.0"}
PROTOCOL_VERSION = "2024-11-05"

TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "search",
        "description": "Search indexed documents in Malaika using BM25, vector kNN, or hybrid RRF with optional domain/language/freshness filters.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "page": {"type": "integer", "default": 1},
                "page_size": {"type": "integer", "default": 10},
                "mode": {
                    "type": "string",
                    "enum": ["bm25", "hybrid", "vector"],
                    "default": "hybrid",
                },
                "rerank": {"type": "boolean", "default": False},
                "include_domains": {"type": "array", "items": {"type": "string"}},
                "exclude_domains": {"type": "array", "items": {"type": "string"}},
                "language": {"type": "string"},
                "published_after": {"type": "string"},
                "indexed_after": {"type": "string"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_context",
        "description": "Retrieve token-budgeted cited Markdown passages from Malaika for grounded LLM synthesis.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "max_tokens": {"type": "integer", "default": 2000},
                "limit": {"type": "integer", "default": 10},
                "mode": {
                    "type": "string",
                    "enum": ["bm25", "hybrid", "vector"],
                    "default": "hybrid",
                },
                "rerank": {"type": "boolean", "default": False},
                "include_domains": {"type": "array", "items": {"type": "string"}},
                "exclude_domains": {"type": "array", "items": {"type": "string"}},
                "language": {"type": "string"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "crawl_url",
        "description": "Seed a new URL into Malaika's crawl frontier.",
        "inputSchema": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
        },
    },
    {
        "name": "recrawl_url",
        "description": "Queue an on-demand SLA recrawl for an indexed URL.",
        "inputSchema": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
        },
    },
    {
        "name": "push_document",
        "description": "Push Markdown or HTML content directly into Malaika's indexing pipeline.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "title": {"type": "string"},
                "markdown": {"type": "string"},
                "html": {"type": "string"},
                "language": {"type": "string", "default": "en"},
                "source_type": {
                    "type": "string",
                    "enum": ["push", "rss", "sitemap", "webhook"],
                    "default": "push",
                },
            },
            "required": ["url"],
        },
    },
]


class MalaikaMCPServer:
    """Stateless JSON-RPC 2.0 handler dispatching MCP tool calls to MalaikaClient."""

    def __init__(self, client: Optional[MalaikaClient] = None):
        self.client = client or MalaikaClient()

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        if name == "search":
            return self.client.search(**arguments)
        if name == "get_context":
            return self.client.get_context(**arguments)
        if name == "crawl_url":
            return self.client.crawl_url(arguments["url"])
        if name == "recrawl_url":
            return self.client.recrawl_url(arguments["url"])
        if name == "push_document":
            return self.client.push_documents([arguments])
        raise ValueError(f"Unknown MCP tool: {name}")

    def handle_request(self, request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        req_id = request.get("id")
        method = request.get("method", "")
        params = request.get("params") or {}

        if method == "notifications/initialized":
            return None

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                },
            }

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"tools": TOOL_DEFINITIONS},
            }

        if method == "tools/call":
            tool_name = params.get("name", "")
            tool_args = params.get("arguments") or {}
            try:
                data = self.call_tool(tool_name, tool_args)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [
                            {"type": "text", "text": json.dumps(data, indent=2)}
                        ],
                        "isError": False,
                    },
                }
            except Exception as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": str(exc)}],
                        "isError": True,
                    },
                }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def serve_stdio(self) -> None:  # pragma: no cover - interactive stdio loop
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError:
                continue
            resp = self.handle_request(req)
            if resp is not None:
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()


if __name__ == "__main__":  # pragma: no cover
    MalaikaMCPServer().serve_stdio()
