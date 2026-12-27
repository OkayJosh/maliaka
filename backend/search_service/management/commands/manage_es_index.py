import json

from django.conf import settings
from django.core.management.base import BaseCommand
from elasticsearch import Elasticsearch

from search_service.infrastructure.index_lifecycle import (
    apply_index_template,
    rollover_index_alias,
    versioned_index_name,
)


class Command(BaseCommand):
    help = "Manage versioned Elasticsearch index templates and atomic zero-downtime alias rollovers."

    def add_arguments(self, parser):
        parser.add_argument(
            "--action",
            choices=["template", "rollover"],
            default="rollover",
        )
        parser.add_argument("--alias", default=settings.ES_INDEX)
        parser.add_argument("--index-version", type=int, default=1)
        parser.add_argument("--shards", type=int, default=None)
        parser.add_argument("--replicas", type=int, default=None)

    def handle(self, *args, **options):
        client = Elasticsearch(
            settings.ES_HOST,
            timeout=settings.ES_TIMEOUT,
            max_retries=3,
            retry_on_timeout=True,
        )
        alias = options["alias"]
        shards = options["shards"]
        replicas = options["replicas"]

        if options["action"] == "template":
            name = apply_index_template(
                client, alias, shards=shards, replicas=replicas
            )
            self.stdout.write(json.dumps({"template": name, "alias": alias}))
            return

        apply_index_template(client, alias, shards=shards, replicas=replicas)
        target_index = versioned_index_name(alias, options["index_version"])
        result = rollover_index_alias(
            client,
            alias,
            target_index,
            shards=shards,
            replicas=replicas,
        )
        self.stdout.write(json.dumps(result))
