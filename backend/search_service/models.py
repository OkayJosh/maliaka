"""Expose infrastructure models to Django's app registry."""

from search_service.infrastructure.models import *  # noqa: F401,F403

__all__ = [name for name in globals() if not name.startswith("_")]
