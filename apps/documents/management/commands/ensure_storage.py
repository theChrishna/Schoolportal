import time

from django.core.management.base import BaseCommand, CommandError

from apps.documents import storage


class Command(BaseCommand):
    help = "Create the private document storage bucket if it does not exist (waits up to 30 s for storage to start)."

    def handle(self, **options):
        last_error = None
        for _ in range(15):
            try:
                self.stdout.write(self.style.SUCCESS(storage.ensure_bucket()))
                return
            except Exception as exc:  # storage still starting
                last_error = exc
                time.sleep(2)
        raise CommandError(f"Could not reach document storage: {last_error}")
