from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass
class Document:
    id: str
    url: str
    title: str
    content: str
    language: str
    indexed_at: datetime


@dataclass
class RecrawlJob:
    id: str
    url: str
    status: str
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None
