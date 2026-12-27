import hashlib
import logging
from pathlib import Path
from typing import Any, Optional, Protocol

from django.conf import settings

LOG = logging.getLogger(__name__)


class BlobStore(Protocol):
    """Content-addressable storage interface for raw fetched HTML blobs."""

    def save_html(self, html: str) -> tuple[str, str]:
        """Persist raw HTML and return (content_hash, blob_key)."""
        ...

    def read_html(self, key_or_hash: str) -> str | None:
        """Read raw HTML by blob_key or content_hash."""
        ...


class FileSystemBlobStore:
    """
    Content-addressable filesystem store for raw HTML/assets.

    Stores payloads under `<base_path>/<sha256[:2]>/<sha256>.html` and returns
    a portable relative `blob_key` (`<sha256[:2]>/<sha256>.html`) so Kafka
    messages stay lightweight and replayable.
    """

    def __init__(self, base_path: str):
        self.base_path = Path(base_path)
        self.base_path.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def key_for_hash(content_hash: str) -> str:
        return f"{content_hash[:2]}/{content_hash}.html"

    def _resolve_path(self, key_or_hash: str) -> Path:
        if "/" in key_or_hash or key_or_hash.endswith(".html"):
            candidate = Path(key_or_hash)
            if candidate.is_absolute():
                return candidate
            return self.base_path / key_or_hash
        return self.base_path / self.key_for_hash(key_or_hash)

    def save_html(self, html: str) -> tuple[str, str]:
        content_hash = hashlib.sha256(html.encode("utf-8")).hexdigest()
        blob_key = self.key_for_hash(content_hash)
        path = self.base_path / blob_key
        path.parent.mkdir(parents=True, exist_ok=True)
        # Avoid rewriting if the blob already exists; fetchers are idempotent.
        if not path.exists():
            try:
                path.write_text(html, encoding="utf-8")
            except OSError:
                LOG.exception("Failed to persist raw HTML blob path=%s", path)
                raise
        return content_hash, blob_key

    def read_html(self, key_or_hash: str) -> str | None:
        if not key_or_hash:
            return None
        path = self._resolve_path(key_or_hash)
        if not path.exists():
            return None
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            LOG.exception("Failed to read raw HTML blob path=%s", path)
            return None


class S3BlobStore:
    """
    S3 / MinIO-compatible object store backend for multi-pod workers.

    Uses lazy `boto3` import (or an injected S3 client for hermetic testing) so
    local filesystem deployments do not require boto3 at runtime.
    """

    def __init__(
        self,
        bucket: str,
        prefix: str = "raw-html",
        endpoint_url: Optional[str] = None,
        region_name: Optional[str] = None,
        access_key: Optional[str] = None,
        secret_key: Optional[str] = None,
        client: Any = None,
    ):
        if not bucket:
            raise ValueError("RAW_BLOB_STORE_S3_BUCKET must be set for S3BlobStore")
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.endpoint_url = endpoint_url or None
        self.region_name = region_name or None
        self.access_key = access_key or None
        self.secret_key = secret_key or None
        self._client = client

    def _get_client(self):
        if self._client is None:
            try:
                import boto3  # type: ignore
            except ImportError as exc:  # pragma: no cover - optional dependency
                raise RuntimeError(
                    "boto3 must be installed to use RAW_BLOB_STORE_BACKEND=s3"
                ) from exc
            kwargs: dict[str, Any] = {}
            if self.endpoint_url:
                kwargs["endpoint_url"] = self.endpoint_url
            if self.region_name:
                kwargs["region_name"] = self.region_name
            if self.access_key:
                kwargs["aws_access_key_id"] = self.access_key
            if self.secret_key:
                kwargs["aws_secret_access_key"] = self.secret_key
            self._client = boto3.client("s3", **kwargs)
        return self._client

    def key_for_hash(self, content_hash: str) -> str:
        rel = f"{content_hash[:2]}/{content_hash}.html"
        return f"{self.prefix}/{rel}" if self.prefix else rel

    def _resolve_key(self, key_or_hash: str) -> str:
        if "/" in key_or_hash or key_or_hash.endswith(".html"):
            return key_or_hash.lstrip("/")
        return self.key_for_hash(key_or_hash)

    def save_html(self, html: str) -> tuple[str, str]:
        content_hash = hashlib.sha256(html.encode("utf-8")).hexdigest()
        blob_key = self.key_for_hash(content_hash)
        client = self._get_client()
        client.put_object(
            Bucket=self.bucket,
            Key=blob_key,
            Body=html.encode("utf-8"),
            ContentType="text/html; charset=utf-8",
        )
        return content_hash, blob_key

    def read_html(self, key_or_hash: str) -> str | None:
        if not key_or_hash:
            return None
        key = self._resolve_key(key_or_hash)
        client = self._get_client()
        try:
            resp = client.get_object(Bucket=self.bucket, Key=key)
            body = resp["Body"].read()
            if isinstance(body, bytes):
                return body.decode("utf-8")
            return str(body)
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code")
            if code in {"NoSuchKey", "404", "NotFound"}:
                return None
            LOG.exception("Failed to read S3 HTML blob bucket=%s key=%s", self.bucket, key)
            return None


def build_blob_store() -> BlobStore:
    """Instantiate the configured raw HTML blob store backend."""
    backend = getattr(settings, "RAW_BLOB_STORE_BACKEND", "filesystem").lower()
    if backend == "s3":
        return S3BlobStore(
            bucket=getattr(settings, "RAW_BLOB_STORE_S3_BUCKET", ""),
            prefix=getattr(settings, "RAW_BLOB_STORE_S3_PREFIX", "raw-html"),
            endpoint_url=getattr(settings, "RAW_BLOB_STORE_S3_ENDPOINT_URL", ""),
            region_name=getattr(settings, "RAW_BLOB_STORE_S3_REGION", ""),
            access_key=getattr(settings, "RAW_BLOB_STORE_S3_ACCESS_KEY", ""),
            secret_key=getattr(settings, "RAW_BLOB_STORE_S3_SECRET_KEY", ""),
        )
    return FileSystemBlobStore(settings.RAW_BLOB_STORE_PATH)
