from django.urls import path

from search_service.interfaces.api.views import (
    SearchView,
    ContextView,
    PushIndexView,
    SuggestionView,
    RecrawlRequestView,
    JobStatusView,
    RecrawlJobListView,
    CrawlRequestView,
    CrawlJobListView,
    CrawlJobDetailView,
)

urlpatterns = [
    path("search/", SearchView.as_view(), name="search"),
    path("context/", ContextView.as_view(), name="context"),
    path("index/", PushIndexView.as_view(), name="push-index"),
    path("suggestions/", SuggestionView.as_view(), name="suggestions"),
    path("recrawl-requests/", RecrawlRequestView.as_view(), name="recrawl-request"),
    path("recrawl-jobs/", RecrawlJobListView.as_view(), name="recrawl-job-list"),
    path("jobs/<uuid:job_id>/", JobStatusView.as_view(), name="job-status"),
    path("crawl-requests/", CrawlRequestView.as_view(), name="crawl-request"),
    path("crawl-jobs/", CrawlJobListView.as_view(), name="crawl-job-list"),
    path(
        "crawl-jobs/<uuid:job_id>/",
        CrawlJobDetailView.as_view(),
        name="crawl-job-detail",
    ),
]
