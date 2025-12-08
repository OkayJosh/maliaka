import os

import django
from django.apps import apps as django_apps
from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend_project.settings")

# Celery may import this module before Django finishes initialising which means
# autodiscovery can't import task modules that touch models. Explicitly running
# django.setup() (only if needed) ensures INSTALLED_APPS are ready for workers
# and beat.
if not django_apps.ready:
    django.setup()

app = Celery("backend_project")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks(force=True)
