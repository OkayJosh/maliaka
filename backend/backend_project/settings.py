import os
import sys
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _running_tests() -> bool:
    """
    Detect Django's test command to avoid requiring external services.

    Relying on sys.argv is a pragmatic approach for local/dev execution and
    keeps unit tests hermetic by default while still allowing Postgres usage
    when explicitly requested via USE_SQLITE=0.
    """
    test_triggers = {"pytest", "test"}
    return any(arg in test_triggers for arg in sys.argv)


def _split_env_list(value: str, delimiter: str = ","):
    if not value:
        return []
    return [item.strip() for item in value.split(delimiter) if item.strip()]


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-secret-key")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"

ALLOWED_HOSTS = ["*"]
API_AUTH_TOKEN = os.environ.get("API_AUTH_TOKEN", "dev-api-token")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django_elasticsearch_dsl",
    "rest_framework",
    "search_service",
]

MIDDLEWARE = [
    "search_service.interfaces.api.middleware.ObservabilityMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "backend_project.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "backend_project.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "search_db"),
        "USER": os.environ.get("POSTGRES_USER", "search_user"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", "search_password"),
        "HOST": os.environ.get("POSTGRES_HOST", "0.0.0.0"),
        "PORT": os.environ.get("POSTGRES_PORT", "5439"),
    }
}

_use_sqlite_env = os.environ.get("USE_SQLITE")
USE_SQLITE = _use_sqlite_env == "1" if _use_sqlite_env is not None else _running_tests()

if USE_SQLITE:
    DATABASES["default"] = {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }

AUTH_PASSWORD_VALIDATORS = []

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 10,
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "search_service.interfaces.api.auth.BearerTokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
        "rest_framework.authentication.BasicAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "100/minute",
        "user": "1000/minute",
    },
}

# Celery
CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", "redis://redis:6379/0")
CELERY_RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", "redis://redis:6379/1")
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = TIME_ZONE

# Elasticsearch
ES_HOST = os.environ.get("ES_HOST", "http://elasticsearch:9200")
ES_INDEX = os.environ.get("ES_INDEX", "search_documents")
ES_TIMEOUT = int(os.environ.get("ES_TIMEOUT", "30"))
ES_NUMBER_OF_SHARDS = int(
    os.environ.get("ES_NUMBER_OF_SHARDS", "1" if DEBUG else "3")
)
ES_NUMBER_OF_REPLICAS = int(
    os.environ.get("ES_NUMBER_OF_REPLICAS", "0" if DEBUG else "1")
)
ES_REFRESH_INTERVAL = os.environ.get("ES_REFRESH_INTERVAL", "5s")

# Observability (Prometheus + optional OpenTelemetry tracing)
OTEL_ENABLED = os.environ.get("OTEL_ENABLED", "0") == "1"
OTEL_SERVICE_NAME = os.environ.get("OTEL_SERVICE_NAME", "malaika-search")
OTEL_EXPORTER_OTLP_ENDPOINT = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "")

ELASTICSEARCH_DSL = {
    "default": {
        "hosts": ES_HOST,
        "timeout": ES_TIMEOUT,
        "max_retries": 3,
        "retry_on_timeout": True,
    }
}
# Disable signal-based auto indexing; bulk indexer pipeline owns writes.
ELASTICSEARCH_DSL_AUTOSYNC = False
ELASTICSEARCH_DSL_AUTO_REFRESH = False
ELASTICSEARCH_DSL_SIGNAL_PROCESSORS = []

# Simple logging
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
}

# Crawling & Kafka defaults
CRAWLER_USER_AGENT = os.environ.get("CRAWLER_USER_AGENT", "web-search-mvp-crawler/1.0")
CRAWLER_MAX_DEPTH = int(os.environ.get("CRAWLER_MAX_DEPTH", "1"))
CRAWLER_MAX_PAGES = int(os.environ.get("CRAWLER_MAX_PAGES", "25"))
# Default to cross-domain crawling unless explicitly set to "1".
CRAWLER_SAME_DOMAIN_ONLY = os.environ.get("CRAWLER_SAME_DOMAIN_ONLY", "0") == "1"
CRAWLER_IGNORE_ROBOTS = os.environ.get("CRAWLER_IGNORE_ROBOTS", "0") == "1"
CRAWLER_PER_DOMAIN_DELAY_SECONDS = float(
    os.environ.get("CRAWLER_PER_DOMAIN_DELAY_SECONDS", "0.5")
)
CRAWLER_JS_RENDERING_ENABLED = (
    os.environ.get("CRAWLER_JS_RENDERING_ENABLED", "0") == "1"
)
CRAWLER_JS_RENDER_TIMEOUT_MS = int(
    os.environ.get("CRAWLER_JS_RENDER_TIMEOUT_MS", "15000")
)
CRAWLER_JS_MIN_TEXT_CHARS = int(
    os.environ.get("CRAWLER_JS_MIN_TEXT_CHARS", "120")
)

# Enrichment quality, chunking, and near-duplicate defaults
ENRICHMENT_MIN_QUALITY_SCORE = float(
    os.environ.get("ENRICHMENT_MIN_QUALITY_SCORE", "0.25")
)
ENRICHMENT_SIMHASH_MAX_DISTANCE = int(
    os.environ.get("ENRICHMENT_SIMHASH_MAX_DISTANCE", "3")
)
ENRICHMENT_DROP_LOW_QUALITY = (
    os.environ.get("ENRICHMENT_DROP_LOW_QUALITY", "1") == "1"
)
ENRICHMENT_DROP_NEAR_DUPLICATES = (
    os.environ.get("ENRICHMENT_DROP_NEAR_DUPLICATES", "1") == "1"
)
ENRICHMENT_CHUNK_TARGET_TOKENS = int(
    os.environ.get("ENRICHMENT_CHUNK_TARGET_TOKENS", "400")
)
ENRICHMENT_CHUNK_MAX_TOKENS = int(
    os.environ.get("ENRICHMENT_CHUNK_MAX_TOKENS", "550")
)

# Hybrid retrieval & embedding defaults
EMBEDDING_PROVIDER = os.environ.get("EMBEDDING_PROVIDER", "hash")
EMBEDDING_DIMENSIONS = int(os.environ.get("EMBEDDING_DIMENSIONS", "384"))
EMBEDDING_API_URL = os.environ.get("EMBEDDING_API_URL", "")
EMBEDDING_API_KEY = os.environ.get("EMBEDDING_API_KEY", "")
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "text-embedding-3-small")
HYBRID_RRF_K = int(os.environ.get("HYBRID_RRF_K", "60"))
_crawler_allowed = _split_env_list(
    os.environ.get("CRAWLER_ALLOWED_SCHEMES", "http,https")
) or ["http", "https"]
CRAWLER_ALLOWED_SCHEMES = tuple(_crawler_allowed)
CRAWLER_SEED_URLS = _split_env_list(
    os.environ.get(
        "CRAWLER_SEED_URLS",
        ",".join(
            [
                "https://en.wikipedia.org/wiki/Main_Page",
                "https://en.wikipedia.org/wiki/Portal:Contents/Outlines",
                "https://www.wikidata.org/wiki/Wikidata:Main_Page",
                "https://dmoztools.net/",
                "https://curlie.org/",
                "https://simple.wikipedia.org/wiki/Main_Page",
            ]
        ),
    )
)
CRAWLER_SCHEDULE_MINUTES = int(os.environ.get("CRAWLER_SCHEDULE_MINUTES", "1"))

KAFKA_BOOTSTRAP_SERVERS = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
KAFKA_DOCUMENT_TOPIC = os.environ.get("KAFKA_DOCUMENT_TOPIC", "discovered-documents")
KAFKA_CLIENT_ID = os.environ.get("KAFKA_CLIENT_ID", "web-search-ingestion")
KAFKA_CONSUMER_GROUP = os.environ.get("KAFKA_CONSUMER_GROUP", "web-search-consumer")
KAFKA_CONSUMER_CONNECT_MAX_ATTEMPTS = int(
    os.environ.get("KAFKA_CONSUMER_CONNECT_MAX_ATTEMPTS", "12")
)
KAFKA_CONSUMER_CONNECT_RETRY_DELAY = int(
    os.environ.get("KAFKA_CONSUMER_CONNECT_RETRY_DELAY", "5")
)

# Pipeline topics & DLQs
KAFKA_DLQ_SUFFIX = os.environ.get("KAFKA_DLQ_SUFFIX", "-dlq")
RAW_FETCH_TOPIC = os.environ.get("RAW_FETCH_TOPIC", "raw_fetch")
RAW_FETCH_DLQ_TOPIC = RAW_FETCH_TOPIC + KAFKA_DLQ_SUFFIX
RAW_FETCHED_TOPIC = os.environ.get("RAW_FETCHED_TOPIC", "raw_fetched_pages")
RAW_FETCHED_DLQ_TOPIC = RAW_FETCHED_TOPIC + KAFKA_DLQ_SUFFIX
PARSED_PAGE_TOPIC = os.environ.get("PARSED_PAGE_TOPIC", "parsed_pages")
PARSED_PAGE_DLQ_TOPIC = PARSED_PAGE_TOPIC + KAFKA_DLQ_SUFFIX
ENRICHED_DOC_TOPIC = os.environ.get("ENRICHED_DOC_TOPIC", "enriched_documents")
ENRICHED_DOC_DLQ_TOPIC = ENRICHED_DOC_TOPIC + KAFKA_DLQ_SUFFIX
INDEX_REQUEST_TOPIC = os.environ.get("INDEX_REQUEST_TOPIC", "index_requests")
INDEX_REQUEST_DLQ_TOPIC = INDEX_REQUEST_TOPIC + KAFKA_DLQ_SUFFIX
KAFKA_TARGET_PARTITIONS = int(os.environ.get("KAFKA_TARGET_PARTITIONS", "64"))
RECRAWL_REQUEST_TOPIC = os.environ.get("RECRAWL_REQUEST_TOPIC", "recrawl_requests")
RECRAWL_REQUEST_DLQ_TOPIC = RECRAWL_REQUEST_TOPIC + KAFKA_DLQ_SUFFIX
RECRAWL_SLA_SECONDS = int(os.environ.get("RECRAWL_SLA_SECONDS", "3600"))

# Raw blob storage for content-addressable HTML (filesystem or S3/MinIO)
RAW_BLOB_STORE_BACKEND = os.environ.get("RAW_BLOB_STORE_BACKEND", "filesystem")
RAW_BLOB_STORE_PATH = os.environ.get(
    "RAW_BLOB_STORE_PATH", str(BASE_DIR / "data" / "raw_blobs")
)
RAW_BLOB_STORE_S3_BUCKET = os.environ.get("RAW_BLOB_STORE_S3_BUCKET", "")
RAW_BLOB_STORE_S3_PREFIX = os.environ.get("RAW_BLOB_STORE_S3_PREFIX", "raw-html")
RAW_BLOB_STORE_S3_ENDPOINT_URL = os.environ.get("RAW_BLOB_STORE_S3_ENDPOINT_URL", "")
RAW_BLOB_STORE_S3_REGION = os.environ.get("RAW_BLOB_STORE_S3_REGION", "")
RAW_BLOB_STORE_S3_ACCESS_KEY = os.environ.get("RAW_BLOB_STORE_S3_ACCESS_KEY", "")
RAW_BLOB_STORE_S3_SECRET_KEY = os.environ.get("RAW_BLOB_STORE_S3_SECRET_KEY", "")

CELERY_BEAT_SCHEDULE = {
    "discover-and-publish-documents": {
        "task": "search_service.tasks.discover_and_publish_documents",
        "schedule": timedelta(minutes=CRAWLER_SCHEDULE_MINUTES),
        "args": (),
    }
}
