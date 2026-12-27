import logging
from typing import Any, Dict, Iterable, List, Optional

from django.conf import settings

LOG = logging.getLogger(__name__)


def build_index_settings(
    shards: Optional[int] = None,
    replicas: Optional[int] = None,
    refresh_interval: Optional[str] = None,
) -> Dict[str, Any]:
    """Return production-ready Elasticsearch index settings from Django settings."""
    return {
        "number_of_shards": int(
            shards
            if shards is not None
            else getattr(settings, "ES_NUMBER_OF_SHARDS", 3)
        ),
        "number_of_replicas": int(
            replicas
            if replicas is not None
            else getattr(settings, "ES_NUMBER_OF_REPLICAS", 1)
        ),
        "refresh_interval": str(
            refresh_interval
            if refresh_interval is not None
            else getattr(settings, "ES_REFRESH_INTERVAL", "5s")
        ),
    }


def build_index_mappings(embedding_dims: Optional[int] = None) -> Dict[str, Any]:
    """Canonical ES 8 mapping for Malaika pages, dense vectors, and citation chunks."""
    dims = int(
        embedding_dims
        if embedding_dims is not None
        else getattr(settings, "EMBEDDING_DIMENSIONS", 384)
    )
    return {
        "properties": {
            "url": {"type": "keyword"},
            "canonical_url": {"type": "keyword"},
            "domain": {"type": "keyword"},
            "title": {"type": "text"},
            "content": {"type": "text"},
            "markdown": {"type": "text"},
            "language": {"type": "keyword"},
            "author": {"type": "keyword"},
            "published_at": {"type": "keyword"},
            "modified_at": {"type": "keyword"},
            "source_type": {"type": "keyword"},
            "content_hash": {"type": "keyword"},
            "simhash": {"type": "keyword"},
            "quality_score": {"type": "float"},
            "authority_score": {"type": "float"},
            "backlinks": {"type": "keyword"},
            "embeddings": {
                "type": "dense_vector",
                "dims": dims,
                "index": True,
                "similarity": "cosine",
            },
            "chunks": {
                "type": "nested",
                "properties": {
                    "chunk_index": {"type": "integer"},
                    "heading": {"type": "text"},
                    "heading_path": {"type": "text"},
                    "text": {"type": "text"},
                    "char_start": {"type": "integer"},
                    "char_end": {"type": "integer"},
                    "token_count": {"type": "integer"},
                },
            },
            "discovered_at": {"type": "date"},
            "indexed_at": {"type": "date"},
            "depth": {"type": "integer"},
        }
    }


def build_index_template(
    alias_name: str,
    *,
    shards: Optional[int] = None,
    replicas: Optional[int] = None,
    refresh_interval: Optional[str] = None,
    embedding_dims: Optional[int] = None,
) -> Dict[str, Any]:
    """Build an ES 8 composable index template matching `<alias_name>-v*` indices."""
    return {
        "index_patterns": [f"{alias_name}-v*"],
        "priority": 200,
        "template": {
            "settings": build_index_settings(
                shards=shards,
                replicas=replicas,
                refresh_interval=refresh_interval,
            ),
            "mappings": build_index_mappings(embedding_dims=embedding_dims),
        },
        "_meta": {
            "managed_by": "malaika",
            "alias": alias_name,
        },
    }


def versioned_index_name(alias_name: str, version: int) -> str:
    if version < 1:
        raise ValueError("version must be >= 1")
    return f"{alias_name}-v{version:06d}"


def build_atomic_alias_swap_actions(
    alias_name: str,
    new_index: str,
    old_indices: Iterable[str] = (),
) -> List[Dict[str, Any]]:
    """Build atomic `update_aliases` actions for zero-downtime index cutover."""
    actions: List[Dict[str, Any]] = []
    for old_idx in old_indices:
        if old_idx and old_idx != new_index:
            actions.append({"remove": {"index": old_idx, "alias": alias_name}})
    actions.append(
        {"add": {"index": new_index, "alias": alias_name, "is_write_index": True}}
    )
    return actions


def apply_index_template(
    es_client: Any,
    alias_name: str,
    *,
    shards: Optional[int] = None,
    replicas: Optional[int] = None,
    refresh_interval: Optional[str] = None,
) -> str:
    template_name = f"{alias_name}-template"
    body = build_index_template(
        alias_name,
        shards=shards,
        replicas=replicas,
        refresh_interval=refresh_interval,
    )
    es_client.indices.put_index_template(name=template_name, body=body)
    LOG.info("Applied ES index template=%s alias=%s", template_name, alias_name)
    return template_name


def rollover_index_alias(
    es_client: Any,
    alias_name: str,
    new_index: str,
    *,
    shards: Optional[int] = None,
    replicas: Optional[int] = None,
    refresh_interval: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Create `new_index` if absent, then atomically swap `alias_name` from any
    existing backing indices to `new_index` in a single `update_aliases` call.
    """
    if not es_client.indices.exists(index=new_index):
        es_client.indices.create(
            index=new_index,
            body={
                "settings": build_index_settings(
                    shards=shards,
                    replicas=replicas,
                    refresh_interval=refresh_interval,
                ),
                "mappings": build_index_mappings(),
            },
        )

    old_indices: List[str] = []
    try:
        existing = es_client.indices.get_alias(name=alias_name)
        if isinstance(existing, dict):
            old_indices = list(existing.keys())
    except Exception:
        old_indices = []

    actions = build_atomic_alias_swap_actions(alias_name, new_index, old_indices)
    es_client.indices.update_aliases(body={"actions": actions})
    LOG.info(
        "Swapped ES alias=%s -> %s (removed=%s)",
        alias_name,
        new_index,
        [i for i in old_indices if i != new_index],
    )
    return {
        "alias": alias_name,
        "new_index": new_index,
        "removed_indices": [i for i in old_indices if i != new_index],
        "actions": actions,
    }
