from django.core.management.base import BaseCommand
from django.db import connection

from apps.core import blank_mode


class Command(BaseCommand):
    help = (
        "Mark this database as the demo data ('demo') or the blank copy for testing the first run ('blank'), or "
        "show its mark (--show). Run by scripts/blank-db.sh and seed_dev_data; see docs/first-run.md."
    )

    def add_arguments(self, parser):
        parser.add_argument("kind", nargs="?", choices=["demo", "blank"])
        parser.add_argument("--show", action="store_true", help="Only print the mark (demo, blank or none).")
        parser.add_argument("--database-name", action="store_true", help="Only print the database name in use.")

    def handle(self, kind, show, database_name, **options):
        if database_name:
            self.stdout.write(connection.settings_dict["NAME"])
            return
        if show or kind is None:
            self.stdout.write(blank_mode.database_mark() or "none")
            return
        blank_mode.set_mark(kind)
        name = connection.settings_dict["NAME"]
        self.stdout.write(self.style.SUCCESS(f"The database {name!r} is marked as {kind}."))
