from rest_framework import serializers

from search_service.infrastructure.models import (
    CollectionApiKeyModel,
    CollectionModel,
    CrawlUrlModel,
    RecrawlJobModel,
)


def _parse_domain_list(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip().lower() for item in value.split(",") if item.strip()]


class SearchFilterMixin(serializers.Serializer):
    mode = serializers.ChoiceField(
        choices=["bm25", "hybrid", "vector"],
        required=False,
        default="bm25",
    )
    rerank = serializers.BooleanField(required=False, default=False)
    include_domains = serializers.CharField(required=False, allow_blank=True, default="")
    exclude_domains = serializers.CharField(required=False, allow_blank=True, default="")
    language = serializers.CharField(required=False, allow_blank=True, default="")
    published_after = serializers.CharField(required=False, allow_blank=True, default="")
    indexed_after = serializers.CharField(required=False, allow_blank=True, default="")
    source_type = serializers.ChoiceField(
        choices=["crawler", "push", "rss", "sitemap", "webhook"],
        required=False,
    )
    collection = serializers.SlugField(required=False, allow_blank=True, default="")

    def get_normalized_filters(self) -> dict:
        data = self.validated_data
        return {
            "include_domains": _parse_domain_list(data.get("include_domains")),
            "exclude_domains": _parse_domain_list(data.get("exclude_domains")),
            "language": (data.get("language") or "").strip().lower() or None,
            "published_after": (data.get("published_after") or "").strip() or None,
            "indexed_after": (data.get("indexed_after") or "").strip() or None,
            "source_type": data.get("source_type") or None,
        }


class SearchQuerySerializer(SearchFilterMixin):
    q = serializers.CharField(required=True)
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(
        required=False, min_value=1, max_value=100, default=10
    )


class ContextQuerySerializer(SearchFilterMixin):
    q = serializers.CharField(required=True)
    mode = serializers.ChoiceField(
        choices=["bm25", "hybrid", "vector"],
        required=False,
        default="hybrid",
    )
    max_tokens = serializers.IntegerField(
        required=False, min_value=100, max_value=32000, default=2000
    )
    limit = serializers.IntegerField(
        required=False, min_value=1, max_value=50, default=10
    )


class SuggestionQuerySerializer(serializers.Serializer):
    q = serializers.CharField(required=True)
    limit = serializers.IntegerField(
        required=False, min_value=1, max_value=20, default=5
    )


class PushDocumentSerializer(serializers.Serializer):
    url = serializers.URLField(max_length=1000)
    title = serializers.CharField(
        required=False, allow_blank=True, max_length=500, default=""
    )
    markdown = serializers.CharField(required=False, allow_blank=True, default="")
    content = serializers.CharField(required=False, allow_blank=True, default="")
    html = serializers.CharField(required=False, allow_blank=True, default="")
    language = serializers.CharField(
        required=False, allow_blank=True, max_length=16, default="en"
    )
    source_type = serializers.ChoiceField(
        choices=["push", "rss", "sitemap", "webhook"],
        required=False,
        default="push",
    )
    author = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, default=None
    )
    published_at = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, default=None
    )
    modified_at = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, default=None
    )
    links = serializers.ListField(
        child=serializers.URLField(max_length=1000),
        required=False,
        default=list,
    )

    def validate(self, attrs):
        if not any(
            (
                (attrs.get("markdown") or "").strip(),
                (attrs.get("content") or "").strip(),
                (attrs.get("html") or "").strip(),
            )
        ):
            raise serializers.ValidationError(
                "At least one of 'markdown', 'content', or 'html' is required."
            )
        return attrs


class PushIndexRequestSerializer(serializers.Serializer):
    documents = PushDocumentSerializer(many=True, min_length=1, max_length=100)


class RecrawlRequestSerializer(serializers.Serializer):
    url = serializers.URLField()


class RecrawlJobSerializer(serializers.ModelSerializer):
    job_id = serializers.UUIDField(source="id", read_only=True)

    class Meta:
        model = RecrawlJobModel
        fields = [
            "id",
            "job_id",
            "url",
            "status",
            "created_at",
            "started_at",
            "completed_at",
            "error_message",
        ]


class CrawlRequestSerializer(serializers.Serializer):
    url = serializers.URLField()


class CrawlJobSerializer(serializers.ModelSerializer):
    class Meta:
        model = CrawlUrlModel
        fields = [
            "id",
            "url",
            "depth",
            "status",
            "last_discovered_at",
            "last_crawled_at",
            "error_message",
            "created_at",
            "updated_at",
        ]


class SearchResultItemSerializer(serializers.Serializer):
    title = serializers.CharField()
    score = serializers.FloatField()
    url = serializers.URLField()
    snippet = serializers.CharField()
    language = serializers.CharField()
    indexed_at = serializers.CharField()


class SearchResponseSerializer(serializers.Serializer):
    query = serializers.CharField()
    page = serializers.IntegerField()
    page_size = serializers.IntegerField()
    total_results = serializers.IntegerField()
    results = SearchResultItemSerializer(many=True)
    timing_ms = serializers.DictField(
        child=serializers.IntegerField(), help_text="Query timing in milliseconds."
    )


class ContextPassageSerializer(serializers.Serializer):
    url = serializers.URLField()
    canonical_url = serializers.URLField()
    domain = serializers.CharField()
    title = serializers.CharField()
    heading_path = serializers.CharField(allow_blank=True)
    markdown = serializers.CharField()
    char_start = serializers.IntegerField()
    char_end = serializers.IntegerField()
    token_count = serializers.IntegerField()
    score = serializers.FloatField()
    fetched_at = serializers.CharField(allow_blank=True)
    content_hash = serializers.CharField(allow_blank=True)
    language = serializers.CharField(allow_blank=True)
    author = serializers.CharField(allow_blank=True, allow_null=True, required=False)
    published_at = serializers.CharField(
        allow_blank=True, allow_null=True, required=False
    )


class ContextResponseSerializer(serializers.Serializer):
    query = serializers.CharField()
    max_tokens = serializers.IntegerField()
    total_tokens = serializers.IntegerField()
    passages = ContextPassageSerializer(many=True)
    timing_ms = serializers.DictField(
        child=serializers.IntegerField(), help_text="Query timing in milliseconds."
    )


class SuggestionResponseSerializer(serializers.Serializer):
    query = serializers.CharField()
    suggestions = serializers.ListField(
        child=serializers.CharField(), help_text="List of suggested completions."
    )


class RecrawlJobListResponseSerializer(serializers.Serializer):
    results = RecrawlJobSerializer(many=True)


class CrawlJobListResponseSerializer(serializers.Serializer):
    results = CrawlJobSerializer(many=True)


class CollectionSerializer(serializers.ModelSerializer):
    index_alias = serializers.CharField(required=False, allow_blank=True)

    class Meta:
        model = CollectionModel
        fields = [
            "id",
            "slug",
            "name",
            "description",
            "index_alias",
            "allowed_domains",
            "recrawl_sla_seconds",
            "retention_days",
            "max_pages_per_domain",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class CollectionApiKeyCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    scopes = serializers.ListField(
        child=serializers.ChoiceField(
            choices=["search", "context", "crawl", "recrawl", "index"]
        ),
        required=False,
        default=lambda: ["search", "context", "crawl", "recrawl", "index"],
    )


class CollectionApiKeySerializer(serializers.ModelSerializer):
    collection = serializers.SlugRelatedField(read_only=True, slug_field="slug")

    class Meta:
        model = CollectionApiKeyModel
        fields = [
            "id",
            "collection",
            "name",
            "key_prefix",
            "scopes",
            "is_active",
            "created_at",
            "last_used_at",
        ]
