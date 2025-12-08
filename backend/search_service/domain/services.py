from datetime import datetime

from search_service.domain.entities import RecrawlJob


def create_recrawl_job(job_id: str, url: str) -> RecrawlJob:
    return RecrawlJob(
        id=job_id,
        url=url,
        status="pending",
        created_at=datetime.utcnow(),
    )
