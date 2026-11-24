from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core import audit
from apps.core.models import Membership
from apps.core.roles import Role


class Command(BaseCommand):
    help = (
        "Make an existing user a platform admin (manages access; sees no student, fee or "
        "salary data unless PLATFORM_ADMIN_FULL_ACCESS is on for a demo group). Also sets is_staff and is_superuser so they can use the Django admin. "
        "Use --remove to end it."
    )

    def add_arguments(self, parser):
        parser.add_argument("email")
        parser.add_argument("--remove", action="store_true", help="End the platform admin role.")

    @transaction.atomic
    def handle(self, email, remove, **options):
        User = get_user_model()
        try:
            user = User.objects.get(email__iexact=email.strip())
        except User.DoesNotExist:
            raise CommandError(f"No user with email {email!r}. Create it first (createsuperuser).")

        active = Membership.objects.filter(user=user, role=Role.PLATFORM_ADMIN, ended_at__isnull=True)
        who = "system: manage.py grant_platform_admin"

        if remove:
            membership = active.first()
            if membership is None:
                raise CommandError(f"{user.email} is not a platform admin.")
            others = Membership.objects.active().filter(role=Role.PLATFORM_ADMIN).exclude(user=user)
            if not others.exists():
                raise CommandError("Refusing to remove the last platform admin.")
            membership.end(ended_by=None)
            audit.record("access_removed", actor_email=who, target=membership, institute=None,
                         changes={"user": user.email, "role": Role.PLATFORM_ADMIN})
            self.stdout.write(self.style.SUCCESS(f"{user.email} is no longer a platform admin."))
            return

        if active.exists():
            self.stdout.write(f"{user.email} is already a platform admin.")
            return

        membership = Membership.objects.create(user=user, role=Role.PLATFORM_ADMIN)
        if not (user.is_staff and user.is_superuser):
            user.is_staff = user.is_superuser = True
            user.save(update_fields=["is_staff", "is_superuser"])
        audit.record("access_granted", actor_email=who, target=membership, institute=None,
                     changes={"user": user.email, "role": Role.PLATFORM_ADMIN})
        self.stdout.write(self.style.SUCCESS(f"{user.email} is now a platform admin."))
