from django.conf import settings
from django_elasticsearch_dsl import Document, fields
from django_elasticsearch_dsl.registries import registry

from search_service.infrastructure.models import DocumentModel


@registry.register_document
class IndexedDocument(Document):
    """Elasticsearch document for indexed web pages and citation-ready chunks."""

    url = fields.KeywordField()
    canonical_url = fields.KeywordField()
    domain = fields.KeywordField()
    title = fields.TextField()
    content = fields.TextField()
    markdown = fields.TextField()
    language = fields.KeywordField()
    author = fields.KeywordField()
    published_at = fields.KeywordField()
    modified_at = fields.KeywordField()
    content_hash = fields.KeywordField()
    simhash = fields.KeywordField()
    quality_score = fields.FloatField()
    authority_score = fields.FloatField()
    backlinks = fields.KeywordField(multi=True)
    chunks = fields.NestedField(
        properties={
            "chunk_index": fields.IntegerField(),
            "heading": fields.TextField(),
            "heading_path": fields.TextField(),
            "text": fields.TextField(),
            "char_start": fields.IntegerField(),
            "char_end": fields.IntegerField(),
            "token_count": fields.IntegerField(),
        }
    )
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
