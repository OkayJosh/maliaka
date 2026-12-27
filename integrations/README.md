# Malaika Integrations (MCP & RAG Adapters)

Decoupled client integrations living outside `backend/search_service/` so runtime
core never depends on MCP or third-party AI frameworks.

## 1. Standalone MCP Server (stdio)

Add to your MCP client config (Claude Desktop, Cursor, Antigravity, etc.):

```json
{
  "mcpServers": {
    "malaika": {
      "command": "python",
      "args": ["-m", "integrations.mcp_server.server"],
      "env": {
        "MALAIKA_BASE_URL": "http://localhost:8000",
        "MALAIKA_API_TOKEN": "dev-api-token"
      }
    }
  }
}
```

Exposed tools:
- `search` — Hybrid / BM25 / vector search with domain, language, and freshness filters.
- `get_context` — Token-budgeted Markdown passages with provenance (`url`, `fetched_at`, `content_hash`, `score`).
- `crawl_url` — Seed a URL into the crawl frontier.
- `recrawl_url` — Queue an on-demand SLA recrawl.
- `push_document` — Push Markdown or HTML directly via `POST /api/v1/index/`.

## 2. LangChain Retriever

```python
from integrations.adapters.langchain import MalaikaRetriever

retriever = MalaikaRetriever(max_tokens=2000, mode="hybrid", include_domains=["docs.python.org"])
docs = retriever.invoke("asyncio task group")
```

## 3. LlamaIndex Retriever

```python
from integrations.adapters.llamaindex import MalaikaLlamaIndexRetriever

retriever = MalaikaLlamaIndexRetriever(max_tokens=2000, mode="hybrid")
nodes = retriever.retrieve("kubernetes statefulset")
```

## 4. Open WebUI Tool

Import `integrations/adapters/open_webui.py` under **Workspace → Tools** in Open WebUI and set `MALAIKA_BASE_URL` and `MALAIKA_API_TOKEN` in Valves.
