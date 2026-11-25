import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.managers import normalize_email_address
from apps.core import audit, blank_mode
from apps.core.models import Membership
from apps.core.roles import Role

WHO = "system: manage.py create_platform_admin"


class Command(BaseCommand):
    help = (
        "Create the first sign-in: one platform admin (system administrator), with nothing else: no group, "
        "institute, students, staff or fees. Asks for the password twice. For a new portal or the blank database "
        "(docs/first-run.md); the platform admin then sets up the organisation on the portal's own screens."
    )

    def add_arguments(self, parser):
        parser.add_argument("email")
        parser.add_argument("--name", default="", help="First name, shown as “Welcome, <name>”.")

    def handle(self, email, name, **options):
        User = get_user_model()
        email = normalize_email_address(email)
        if "@" not in email:
            raise CommandError("Give an email address, e.g. create_platform_admin you@example.test")
        if User.objects.filter(email__iexact=email).exists():
            raise CommandError(f"Someone can already sign in with {email}. To make them platform admin, use "
                               "grant_platform_admin.")

        password = self.ask_password(User(email=email, first_name=name))
        with transaction.atomic():
            # The person typed their own password here, so they are not asked to change it at the first sign-in.
            user = User.objects.create_user(email=email, password=password, first_name=name.strip(),
                                            is_staff=True, is_superuser=True)
            membership = Membership.objects.create(user=user, role=Role.PLATFORM_ADMIN)
            audit.record("access_granted", actor_email=WHO, target=membership, institute=None,
                         changes={"user": user.email, "role": Role.PLATFORM_ADMIN})

        self.stdout.write(self.style.SUCCESS(f"{email} is the platform admin. Nothing else was created."))
        where = "the blank database" if blank_mode.is_on() else "this database"
        self.stdout.write(f"Sign in at http://localhost:8000 to set up the organisation in {where}.")

    def ask_password(self, user):
        for _attempt in range(3):
            password = getpass.getpass("Password: ")
            again = getpass.getpass("Password again: ")
            if password != again:
                self.stderr.write("The two passwords are not the same. Please type them again.")
                continue
            try:
                validate_password(password, user)
            except ValidationError as error:
                self.stderr.write(" ".join(error.messages))
                continue
            return password
        raise CommandError("No password was set, so nothing was created.")
