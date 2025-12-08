from django.contrib import admin
from django.urls import path, include

from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularSwaggerView,
    SpectacularRedocView,
)

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("search_service.interfaces.api.urls")),
    path("docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("swagger.json", SpectacularAPIView.as_view(), name="schema-json"),
    path("redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc-ui"),
]
