from django.contrib import admin
from django.http import HttpResponse, JsonResponse
from django.urls import path, include

from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularSwaggerView,
    SpectacularRedocView,
)

from search_service.infrastructure.telemetry import METRICS


def metrics_view(_request):
    return HttpResponse(
        METRICS.render_prometheus(),
        content_type="text/plain; version=0.0.4; charset=utf-8",
    )


def healthz_view(_request):
    return JsonResponse({"status": "ok", "service": "malaika"})


urlpatterns = [
    path("healthz", healthz_view, name="healthz"),
    path("metrics", metrics_view, name="prometheus-metrics"),
    path("admin/", admin.site.urls),
    path("api/v1/", include("search_service.interfaces.api.urls")),
    path("docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("swagger.json", SpectacularAPIView.as_view(), name="schema-json"),
    path("redoc/", SpectacularRedocView.as_view(url_name="redoc-ui"), name="redoc-ui"),
]
