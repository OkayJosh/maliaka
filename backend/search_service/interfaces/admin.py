from django.contrib import admin

from search_service.infrastructure.models import (
    CrawlUrlModel,
    DocumentModel,
    RecrawlJobModel,
)


@admin.register(DocumentModel)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ("url", "language", "indexed_at")
    search_fields = ("url", "title")


@admin.register(RecrawlJobModel)
class RecrawlJobAdmin(admin.ModelAdmin):
    list_display = ("url", "status", "created_at", "completed_at")
    search_fields = ("url",)
    list_filter = ("status",)


@admin.register(CrawlUrlModel)
class CrawlUrlAdmin(admin.ModelAdmin):
    list_display = ("url", "status", "depth", "last_discovered_at", "last_crawled_at")
    search_fields = ("url",)
    list_filter = ("status",)
