from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("search_service", "0005_recrawl_sla_fields"),
    ]

    operations = [
        migrations.AddField(
            model_name="crawlurlmodel",
            name="content_hash",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="crawlurlmodel",
            name="etag",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
        migrations.AddField(
            model_name="crawlurlmodel",
            name="last_modified",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
    ]
