import uuid
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("search_service", "0006_crawlurl_http_cache_fields"),
    ]

    operations = [
        migrations.CreateModel(
            name="PageLinkModel",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("source_url", models.URLField(max_length=1000)),
                ("target_url", models.URLField(db_index=True, max_length=1000)),
                ("source_domain", models.CharField(db_index=True, max_length=255)),
                ("target_domain", models.CharField(db_index=True, max_length=255)),
                ("discovered_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=("source_url", "target_url"),
                        name="uniq_page_link_edge",
                    )
                ],
            },
        ),
    ]
