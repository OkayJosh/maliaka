from django.db import models
import uuid


class DocumentModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    url = models.URLField(max_length=1000, unique=True)
    title = models.CharField(max_length=500, blank=True)
    content = models.TextField(blank=True)
    language = models.CharField(max_length=10, default="en")
    indexed_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.url


class RecrawlJobModel(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("in_progress", "In progress"),
        ("completed", "Completed"),
        ("failed", "Failed"),
        ("expired", "Expired"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    url = models.URLField(max_length=1000)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    deadline = models.DateTimeField(null=True, blank=True)
    priority = models.IntegerField(default=0)
    collection_slug = models.CharField(
        max_length=120, blank=True, default="", db_index=True
    )

    def __str__(self):
        return f"{self.url} ({self.status})"


class CrawlUrlModel(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("in_progress", "In progress"),
        ("completed", "Completed"),
        ("failed", "Failed"),
        ("skipped", "Skipped"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    url = models.URLField(max_length=1000, unique=True)
    depth = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    last_discovered_at = models.DateTimeField(auto_now_add=True)
    last_crawled_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True)
    etag = models.CharField(max_length=255, blank=True, default="")
    last_modified = models.CharField(max_length=255, blank=True, default="")
    content_hash = models.CharField(max_length=64, blank=True, default="")
    domain_hash = models.BigIntegerField(null=True, blank=True)
    collection_slug = models.CharField(
        max_length=120, blank=True, default="", db_index=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return f"{self.url} ({self.status})"


class CollectionModel(models.Model):
    """Isolated multi-tenant / vertical search index collection."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.SlugField(max_length=120, unique=True)
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True, default="")
    index_alias = models.CharField(max_length=200, unique=True)
    allowed_domains = models.JSONField(default=list, blank=True)
    recrawl_sla_seconds = models.PositiveIntegerField(default=3600)
    retention_days = models.PositiveIntegerField(default=90)
    max_pages_per_domain = models.PositiveIntegerField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["slug"]

    def __str__(self):
        return f"{self.slug} ({self.index_alias})"


class CollectionApiKeyModel(models.Model):
    """Scoped bearer API key bound to a single CollectionModel (stored as SHA-256 hash)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    collection = models.ForeignKey(
        CollectionModel,
        on_delete=models.CASCADE,
        related_name="api_keys",
    )
    name = models.CharField(max_length=120)
    key_prefix = models.CharField(max_length=16, db_index=True)
    key_hash = models.CharField(max_length=64, unique=True)
    scopes = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.collection.slug}:{self.key_prefix}…"


class PageLinkModel(models.Model):
    """Directed link-graph edges discovered during parsing for backlinks & authority."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source_url = models.URLField(max_length=1000)
    target_url = models.URLField(max_length=1000, db_index=True)
    source_domain = models.CharField(max_length=255, db_index=True)
    target_domain = models.CharField(max_length=255, db_index=True)
    discovered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source_url", "target_url"],
                name="uniq_page_link_edge",
            )
        ]

    def __str__(self):
        return f"{self.source_url} -> {self.target_url}"
