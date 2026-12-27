import hashlib
import secrets
from typing import Iterable, Optional, Tuple

from django.conf import settings
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework import authentication, exceptions

from search_service.infrastructure.models import CollectionApiKeyModel, CollectionModel

DEFAULT_COLLECTION_SCOPES = ["search", "context", "crawl", "recrawl", "index"]


def hash_api_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def mint_collection_api_key(
    collection: CollectionModel,
    name: str,
    scopes: Optional[Iterable[str]] = None,
) -> Tuple[CollectionApiKeyModel, str]:
    """Generate a new collection-scoped bearer key and store only its SHA-256 hash."""
    raw_secret = f"mlk_{secrets.token_urlsafe(32)}"
    prefix = raw_secret[:12]
    scope_list = list(scopes) if scopes else list(DEFAULT_COLLECTION_SCOPES)
    record = CollectionApiKeyModel.objects.create(
        collection=collection,
        name=name,
        key_prefix=prefix,
        key_hash=hash_api_token(raw_secret),
        scopes=scope_list,
        is_active=True,
    )
    return record, raw_secret


class BearerTokenAuthentication(authentication.BaseAuthentication):
    """
    Bearer token auth supporting both the global operator `API_AUTH_TOKEN`
    and collection-scoped multi-tenant `CollectionApiKeyModel` tokens.
    """

    keyword = "Bearer"

    def authenticate(self, request):
        header = request.META.get("HTTP_AUTHORIZATION", "")
        if not header:
            raise exceptions.AuthenticationFailed("Missing Authorization header")

        parts = header.split()
        if len(parts) != 2 or parts[0] != self.keyword:
            raise exceptions.AuthenticationFailed("Invalid Authorization header")

        token = parts[1].strip()
        expected = getattr(settings, "API_AUTH_TOKEN", "")
        if expected and secrets.compare_digest(token, expected):
            user = User(username="api-token")
            user.is_active = True
            return (
                user,
                {
                    "scope": "global",
                    "collection": None,
                    "scopes": ["*"],
                },
            )

        token_hash = hash_api_token(token)
        key_record = (
            CollectionApiKeyModel.objects.select_related("collection")
            .filter(key_hash=token_hash, is_active=True, collection__is_active=True)
            .first()
        )
        if key_record is not None:
            CollectionApiKeyModel.objects.filter(pk=key_record.pk).update(
                last_used_at=timezone.now()
            )
            user = User(username=f"collection:{key_record.collection.slug}")
            user.is_active = True
            return (
                user,
                {
                    "scope": "collection",
                    "collection": key_record.collection,
                    "scopes": list(key_record.scopes or DEFAULT_COLLECTION_SCOPES),
                    "key_id": str(key_record.id),
                },
            )

        if not expected:
            raise exceptions.AuthenticationFailed("API authentication is disabled")
        raise exceptions.AuthenticationFailed("Invalid API token")
