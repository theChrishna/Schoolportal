import os

from django.apps import apps
from django.conf import settings
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core import blank_mode
from apps.core import audit
from apps.core.models import Group, Institute, Membership
from apps.core.roles import Role

# FAKE data for local development only.
GROUPS = [
    ("Demo Education Group", "demo", [("Demo College of Arts", "ARTS"), ("Demo College of Science", "SCI")]),
    ("Other Demo Group", "other", [("Other Demo Institute", "OTH")]),
]

# (email, first name, role, group slug, institute code or None)
PEOPLE = [
    ("platform@example.test", "Platform", Role.PLATFORM_ADMIN, None, None),
    ("chairman@example.test", "Chairman", Role.CHAIRMAN, "demo", None),
    ("head.arts@example.test", "Head Arts", Role.INSTITUTE_HEAD, "demo", "ARTS"),
    ("head.science@example.test", "Head Science", Role.INSTITUTE_HEAD, "demo", "SCI"),
    ("accountant.arts@example.test", "Accountant Arts", Role.ACCOUNTANT, "demo", "ARTS"),
    ("accountant.both@example.test", "Accountant Both", Role.ACCOUNTANT, "demo", "ARTS"),
    ("accountant.both@example.test", "Accountant Both", Role.ACCOUNTANT, "demo", "SCI"),
    ("hr.arts@example.test", "HR Arts", Role.HR, "demo", "ARTS"),
    ("registrar.arts@example.test", "Registrar Arts", Role.REGISTRAR, "demo", "ARTS"),
    ("cashier.arts@example.test", "Cashier Arts", Role.CASHIER, "demo", "ARTS"),
    ("head.other@example.test", "Head Other", Role.INSTITUTE_HEAD, "other", "OTH"),
]


class Command(BaseCommand):
    help = (
        "Create FAKE demo groups, institutes and one user per role (development only). "
        "All seeded users get the password from DEV_SEED_PASSWORD. Safe to run again."
    )

    @transaction.atomic
    def handle(self, **options):
        blank_mode.refuse_seeding("seed_dev_data")
        if not settings.DEBUG:
            raise CommandError("Refusing to seed: DJANGO_DEBUG is off. Fake data is for development only.")
        password = os.environ.get("DEV_SEED_PASSWORD", "")
        if len(password) < 12:
            raise CommandError("Set DEV_SEED_PASSWORD (12+ characters) in .env first.")

        User = get_user_model()
        groups, institutes = {}, {}
        for group_name, slug, insts in GROUPS:
            group, _ = Group.objects.get_or_create(slug=slug, defaults={"name": group_name})
            if not group.is_demo:  # FAKE groups: the platform admin's full access mode may work here
                group.is_demo = True
                group.save(update_fields=["is_demo"])
            groups[slug] = group
            for name, code in insts:
                inst, _ = Institute.objects.get_or_create(group=group, code=code, defaults={"name": name})
                institutes[(slug, code)] = inst

        for email, first_name, role, slug, code in PEOPLE:
            user, created = User.objects.get_or_create(email=email, defaults={"first_name": first_name})
            if created or not user.check_password(password):
                user.set_password(password)
                user.must_change_password = False  # seed commands are excepted from the rule
                user._skip_forced_change = True
                user.save()
            if role == Role.PLATFORM_ADMIN and not user.is_superuser:
                user.is_staff = user.is_superuser = True
                user.save(update_fields=["is_staff", "is_superuser"])

            group = groups.get(slug)
            institute = institutes.get((slug, code))
            membership, made = Membership.objects.get_or_create(
                user=user, role=role, group=group, institute=institute, ended_at__isnull=True
            )
            if made:
                audit.record("access_granted", actor_email="system: seed_dev_data", target=membership,
                             institute=institute, group=group,
                             changes={"user": email, "role": role, "scope": membership.scope_label})

        blank_mode.set_mark("demo")  # this database holds the demo data (docs/first-run.md)
        self.stdout.write(self.style.SUCCESS(
            f"Seeded {len(groups)} groups, {len(institutes)} institutes and "
            f"{len({p[0] for p in PEOPLE})} users. Password: the DEV_SEED_PASSWORD value in .env."
        ))
        for email in dict.fromkeys(p[0] for p in PEOPLE):
            self.stdout.write(f"  {email}")

        if apps.is_installed("apps.students"):
            self.stdout.write("Students:")
            call_command("seed_dev_students", stdout=self.stdout._out)
        if apps.is_installed("apps.documents"):
            self.stdout.write("Documents:")
            call_command("seed_dev_documents", stdout=self.stdout._out)
        if apps.is_installed("apps.scholarships"):
            self.stdout.write("Scholarships:")
            call_command("seed_dev_scholarships", stdout=self.stdout._out)
