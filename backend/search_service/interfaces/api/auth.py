from django.conf import settings
from django.contrib.auth.models import User
from rest_framework import authentication, exceptions


class BearerTokenAuthentication(authentication.BaseAuthentication):
    """Simple bearer token auth backed by a static API token setting."""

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
        if not expected:
            raise exceptions.AuthenticationFailed("API authentication is disabled")
        if token != expected:
            raise exceptions.AuthenticationFailed("Invalid API token")

        # We do not rely on persisted users for API token auth; return an in-memory user.
        user = User(username="api-token")
        user.is_active = True
        return (user, None)
