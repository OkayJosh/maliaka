from django.db import migrations, models
from urllib.parse import urlsplit

PARTITIONS = 16


def _domain_hash_from_url(url: str) -> int:
    if not url:
        return 0
    domain = urlsplit(url).netloc.lower()
    # Use Python's hash for backfill; partitioning uses Postgres hashtext which is stable per cluster.
    return hash(domain)


def backfill_domain_hash(apps, schema_editor):
    CrawlUrl = apps.get_model("search_service", "CrawlUrlModel")
    db_alias = schema_editor.connection.alias
    for obj in CrawlUrl.objects.using(db_alias).all().only("id", "url"):
        obj.domain_hash = _domain_hash_from_url(obj.url)
        obj.save(update_fields=["domain_hash"])


def create_partitioned_frontier(apps, schema_editor):
    cursor = schema_editor.connection.cursor()
    # Use Postgres hashtext() for server-side consistent partitioning.
    # 1) Ensure domain_hash is populated on existing rows.
    cursor.execute(
        "UPDATE search_service_crawlurlmodel "
        "SET domain_hash = hashtext(lower((regexp_matches(url, '^[a-z]+://([^/]+)'))[1])) "
        "WHERE domain_hash IS NULL;"
    )

    # 2) Create new partitioned table with a unique constraint that includes domain_hash.
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS search_service_crawlurlmodel_new
        (LIKE search_service_crawlurlmodel INCLUDING DEFAULTS INCLUDING CONSTRAINTS EXCLUDING INDEXES)
        PARTITION BY HASH (domain_hash);
        """
    )
    cursor.execute(
        """
        ALTER TABLE search_service_crawlurlmodel_new
        DROP CONSTRAINT IF EXISTS search_service_crawlurlmodel_url_key;
        """
    )
    cursor.execute(
        """
        ALTER TABLE search_service_crawlurlmodel_new
        ADD CONSTRAINT crawlurl_url_hash_key UNIQUE (url, domain_hash);
        """
    )

    # 3) Create hash partitions with per-partition indexes.
    for i in range(PARTITIONS):
        cursor.execute(
            f"""
            CREATE TABLE IF NOT EXISTS search_service_crawlurlmodel_p{i}
            PARTITION OF search_service_crawlurlmodel_new
            FOR VALUES WITH (MODULUS {PARTITIONS}, REMAINDER {i});
            CREATE INDEX IF NOT EXISTS crawlurl_status_idx_p{i}
              ON search_service_crawlurlmodel_p{i} (status, last_discovered_at);
            """
        )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS search_service_crawlurlmodel_default
        PARTITION OF search_service_crawlurlmodel_new DEFAULT;
        """
    )

    # 4) Copy data into the new partitioned table.
    cursor.execute(
        """
        INSERT INTO search_service_crawlurlmodel_new
        SELECT * FROM search_service_crawlurlmodel;
        """
    )

    # 5) Swap tables.
    cursor.execute(
        """
        ALTER TABLE search_service_crawlurlmodel RENAME TO search_service_crawlurlmodel_old;
        ALTER TABLE search_service_crawlurlmodel_new RENAME TO search_service_crawlurlmodel;
        DROP TABLE search_service_crawlurlmodel_old CASCADE;
        """
    )


def drop_partitioned_frontier(apps, schema_editor):
    cursor = schema_editor.connection.cursor()
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS search_service_crawlurlmodel_unpartitioned
        (LIKE search_service_crawlurlmodel INCLUDING ALL);
        INSERT INTO search_service_crawlurlmodel_unpartitioned
        SELECT * FROM search_service_crawlurlmodel;
        DROP TABLE search_service_crawlurlmodel CASCADE;
        ALTER TABLE search_service_crawlurlmodel_unpartitioned RENAME TO search_service_crawlurlmodel;
        """
    )


class Migration(migrations.Migration):
    dependencies = [
        (
            "search_service",
            "0003_alter_crawlurlmodel_url_alter_documentmodel_url_and_more",
        ),
    ]

    operations = [
        migrations.AddField(
            model_name="crawlurlmodel",
            name="domain_hash",
            field=models.BigIntegerField(blank=True, null=True),
        ),
        # migrations.RunPython(backfill_domain_hash, migrations.RunPython.noop),
        # migrations.RunSQL(create_partitioned_frontier, drop_partitioned_frontier),
    ]
