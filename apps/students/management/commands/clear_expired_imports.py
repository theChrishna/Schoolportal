from django.apps import apps
from django.core.management.base import BaseCommand

from apps.students.importer import clear_expired_imports


class Command(BaseCommand):
    help = "Clear student import previews and bulk document uploads older than 24 hours (all institutes)."

    def handle(self, **options):
        count = clear_expired_imports()
        self.stdout.write(self.style.SUCCESS(f"Cleared {count} expired student import preview(s)."))
        if apps.is_installed("apps.documents"):
            from apps.documents.bulk import clear_expired_bulk_uploads

            count = clear_expired_bulk_uploads()
            self.stdout.write(self.style.SUCCESS(f"Cleared {count} expired bulk document upload(s)."))
        if apps.is_installed("apps.staff"):
            from apps.staff.importer import clear_expired as clear_staff

            count = clear_staff()
            self.stdout.write(self.style.SUCCESS(f"Cleared {count} expired staff import preview(s)."))
        if apps.is_installed("apps.scholarships"):
            from apps.scholarships.importer import clear_expired

            count = clear_expired()
            self.stdout.write(self.style.SUCCESS(f"Cleared {count} expired scholarship list upload(s)."))
