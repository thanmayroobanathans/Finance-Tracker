"""Runs during the Vercel build (see pyproject.toml): apply migrations to the hosted database."""
import os

from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Build step for Vercel: migrate the database if one is connected."

    def handle(self, *args, **options):
        if not (os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL")):
            self.stdout.write(self.style.WARNING(
                "No DATABASE_URL yet: skipping migrations. Connect a Neon database in Vercel, then redeploy."
            ))
            return
        call_command("migrate", interactive=False, verbosity=1)
        self.stdout.write(self.style.SUCCESS("Database is up to date."))
