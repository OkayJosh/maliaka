import logging
from time import sleep

from django.core.management.base import BaseCommand
from django.db import connection, transaction

logger = logging.getLogger(__name__)

BATCH_SIZE = 50_000
SLEEP_SECONDS = 0.05  # small pause to ease WAL/IO


class Command(BaseCommand):
    help = "Backfill domain_hash in safe batches without ORM row-by-row work."

    def add_arguments(self, parser):
        parser.add_argument(
            "--batch-size",
            type=int,
            default=BATCH_SIZE,
            help="Rows per batch (default 50k).",
        )
        parser.add_argument(
            "--sleep",
            type=float,
            default=SLEEP_SECONDS,
            help="Sleep between batches (seconds).",
        )

    def handle(self, *args, **options):
        batch_size = options["batch_size"]
        sleep_seconds = options["sleep"]

        total = 0
        while True:
            updated = self._update_batch(batch_size)
            if updated == 0:
                break
            total += updated
            logger.info("Updated %s rows (total %s)", updated, total)
            if sleep_seconds:
                sleep(sleep_seconds)

        logger.info("Backfill complete. Total rows updated: %s", total)

    @staticmethod
    def _update_batch(batch_size: int) -> int:
        """
        Use pure SQL with SKIP LOCKED to avoid long locks. The domain is parsed
        from the URL using a light regex; adjust if scheme-less URLs exist.
        """
        with connection.cursor() as cursor, transaction.atomic():
            cursor.execute(
                """
                WITH candidate AS (
                    SELECT id
                    FROM search_service_crawlurlmodel
                    WHERE domain_hash IS NULL
                    ORDER BY id
                    LIMIT %s
                    FOR UPDATE SKIP LOCKED
                )
                UPDATE search_service_crawlurlmodel AS t
                SET domain_hash = hashtext(lower((regexp_matches(t.url, '^[a-z]+://([^/]+)'))[1]))
                FROM candidate
                WHERE t.id = candidate.id
                RETURNING 1;
                """,
                [batch_size],
            )
            return len(cursor.fetchall())
