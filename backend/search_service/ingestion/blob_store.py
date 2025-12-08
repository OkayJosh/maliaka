import hashlib
import logging
from pathlib import Path

LOG = logging.getLogger(__name__)


class FileSystemBlobStore:
    """
    Simple content-addressable store for raw HTML/assets.

    This keeps raw payloads on disk keyed by SHA256 so tokenization/indexing
    can be replayed without a refetch. Production should point this at an
    object store (S3/GCS) with lifecycle policies.
    """

    def __init__(self, base_path: str):
        self.base_path = Path(base_path)
        self.base_path.mkdir(parents=True, exist_ok=True)

    def save_html(self, html: str) -> tuple[str, str]:
        content_hash = hashlib.sha256(html.encode("utf-8")).hexdigest()
        subdir = self.base_path / content_hash[:2]
        subdir.mkdir(parents=True, exist_ok=True)
        path = subdir / f"{content_hash}.html"
        # Avoid rewriting if the blob already exists; fetchers are idempotent.
        if not path.exists():
            try:
                path.write_text(html, encoding="utf-8")
            except OSError:
                LOG.exception("Failed to persist raw HTML blob path=%s", path)
        return content_hash, str(path)

    def read_html(self, content_hash: str) -> str | None:
        path = self.base_path / content_hash[:2] / f"{content_hash}.html"
        if not path.exists():
            return None
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            LOG.exception("Failed to read raw HTML blob path=%s", path)
            return None
