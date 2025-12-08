"""Celery entrypoints discovered automatically by `celery app.autodiscover_tasks()`."""

# Import the actual task module so Celery registers the shared_task when search_service.tasks
# is loaded by autodiscovery. Without this, the worker never imports the nested module.
from search_service.interfaces.tasks.page_discovery import (  # noqa: F401
    discover_and_publish_documents,
)

__all__ = ["discover_and_publish_documents"]
