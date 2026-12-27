from django.conf import settings
from django_elasticsearch_dsl import Document, fields
from django_elasticsearch_dsl.registries import registry
from elasticsearch_dsl import DenseVector

from search_service.infrastructure.models import DocumentModel


class DenseVectorField(fields.DEDField, DenseVector):
    """ES 8 dense_vector field wrapper for django-elasticsearch-dsl Documents."""


@registry.register_document
class IndexedDocument(Document):
    """Elasticsearch document for indexed web pages, vectors, and citation chunks."""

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
    source_type = fields.KeywordField()
    backlinks = fields.KeywordField(multi=True)
    embeddings = DenseVectorField(
        dims=getattr(settings, "EMBEDDING_DIMENSIONS", 384),
        index=True,
        similarity="cosine",
    )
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
            "number_of_shards": getattr(settings, "ES_NUMBER_OF_SHARDS", 3),
            "number_of_replicas": getattr(settings, "ES_NUMBER_OF_REPLICAS", 1),
            "refresh_interval": getattr(settings, "ES_REFRESH_INTERVAL", "5s"),
        }

    class Django:
        model = DocumentModel
        fields = []
