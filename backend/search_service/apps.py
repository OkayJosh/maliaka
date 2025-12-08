from django.apps import AppConfig


class SearchServiceConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "search_service"

    def ready(self):
        # Ensure document definitions are registered when the app loads
        from . import documents  # noqa: F401
        from .infrastructure.elasticsearch_health import ensure_disk_watermarks_relaxed

        ensure_disk_watermarks_relaxed()
