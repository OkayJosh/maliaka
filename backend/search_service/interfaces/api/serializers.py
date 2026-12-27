from rest_framework import serializers

from search_service.infrastructure.models import CrawlUrlModel, RecrawlJobModel


class SearchQuerySerializer(serializers.Serializer):
    q = serializers.CharField(required=True)
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(
        required=False, min_value=1, max_value=100, default=10
    )


class SuggestionQuerySerializer(serializers.Serializer):
    q = serializers.CharField(required=True)
    limit = serializers.IntegerField(
        required=False, min_value=1, max_value=20, default=5
    )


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


class SuggestionResponseSerializer(serializers.Serializer):
    query = serializers.CharField()
    suggestions = serializers.ListField(
        child=serializers.CharField(), help_text="List of suggested completions."
    )


class RecrawlJobListResponseSerializer(serializers.Serializer):
    results = RecrawlJobSerializer(many=True)


class CrawlJobListResponseSerializer(serializers.Serializer):
    results = CrawlJobSerializer(many=True)
