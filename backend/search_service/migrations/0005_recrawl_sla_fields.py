from datetime import timedelta

from django.db import migrations, models
from django.utils import timezone


def backfill_due_deadline(apps, schema_editor):
    RecrawlJob = apps.get_model("search_service", "RecrawlJobModel")
    db_alias = schema_editor.connection.alias
    now = timezone.now()
    for obj in RecrawlJob.objects.using(db_alias).all().only("id", "created_at"):
        due = obj.created_at or now
        obj.due_at = due
        obj.deadline = due + timedelta(hours=1)
        obj.priority = 10
        obj.save(update_fields=["due_at", "deadline", "priority"])


class Migration(migrations.Migration):
    dependencies = [
        ("search_service", "0004_partition_crawlurl_frontier"),
    ]

    operations = [
        migrations.AddField(
            model_name="recrawljobmodel",
            name="deadline",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="recrawljobmodel",
            name="due_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="recrawljobmodel",
            name="priority",
            field=models.IntegerField(default=0),
        ),
        migrations.RunPython(backfill_due_deadline, migrations.RunPython.noop),
        migrations.AlterIndexTogether(
            name="recrawljobmodel",
            index_together={("status", "due_at"), ("status", "deadline")},
        ),
    ]
