from django.conf import settings
from django_elasticsearch_dsl import Document, fields
from django_elasticsearch_dsl.registries import registry

from search_service.infrastructure.models import DocumentModel


@registry.register_document
class IndexedDocument(Document):
    """Elasticsearch document for indexed web pages."""

    url = fields.KeywordField()
    title = fields.TextField()
    content = fields.TextField()
    language = fields.KeywordField()
    indexed_at = fields.DateField()

    class Index:
        name = settings.ES_INDEX
        settings = {
            "number_of_shards": 1,
            "number_of_replicas": 0,
        }

    class Django:
        model = DocumentModel
        fields = []
