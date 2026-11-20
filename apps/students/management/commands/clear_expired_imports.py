from django.core.management.base import BaseCommand

from apps.students.importer import clear_expired_imports


class Command(BaseCommand):
    help = "Clear the stored rows of student import previews older than 24 hours (all institutes)."

    def handle(self, **options):
        count = clear_expired_imports()
        self.stdout.write(self.style.SUCCESS(f"Cleared {count} expired import preview(s)."))
