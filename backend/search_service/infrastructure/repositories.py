from search_service.infrastructure.models import DocumentModel, RecrawlJobModel


def create_or_update_document(
    url: str, title: str, content: str, language: str = "en"
) -> DocumentModel:
    obj, _ = DocumentModel.objects.update_or_create(
        url=url,
        defaults={
            "title": title,
            "content": content,
            "language": language,
        },
    )
    return obj


def create_recrawl_job(
    url: str, due_at=None, deadline=None, priority: int = 10
) -> RecrawlJobModel:
    return RecrawlJobModel.objects.create(
        url=url,
        due_at=due_at,
        deadline=deadline,
        priority=priority,
    )


def get_recrawl_job(job_id: str) -> RecrawlJobModel:
    return RecrawlJobModel.objects.get(pk=job_id)
