"""
Blank mode: a separate, empty database for testing the first run of a new organisation (docs/first-run.md).

Switched by PORTAL_MODE in .env (config/portal_mode.py chooses the database and bucket). Here: the mark that says
what a database is for, and the guards that keep the demo data and the blank copy apart:
  - the portal refuses to start (system check) when the mark and PORTAL_MODE disagree;
  - the seed commands refuse to fill a blank database;
  - the mark "blank" can only be set in blank mode, on an empty database named "..._blank".
Blank mode is for development only and must never be enabled in production (docs/LOCK-LATER.md).
"""

from django.conf import settings
from django.core import checks
from django.core.management.base import CommandError
from django.db import DatabaseError, connection

from config.portal_mode import BLANK, BLANK_SUFFIX, DEMO


def is_on():
    return bool(getattr(settings, "BLANK_MODE", False))


def database_mark():
    """"demo", "blank", or None when this database is not marked (or not migrated yet)."""
    from .models import DatabaseMark

    try:
        mark = DatabaseMark.objects.filter(pk=1).values_list("kind", flat=True).first()
    except DatabaseError:  # the table does not exist yet (a database being created)
        return None
    return mark


def mark_problem():
    """The reason the portal must not run on this database, or None when the mark fits PORTAL_MODE."""
    mark = database_mark()
    if is_on() and mark == DEMO:
        return ("PORTAL_MODE=blank, but this database is marked as the demo data. Blank mode never opens the demo "
                "data. Check DATABASE_URL, or set PORTAL_MODE=demo.")
    if not is_on() and mark == BLANK:
        return ("This database is marked as the blank copy, but PORTAL_MODE is not 'blank'. Set PORTAL_MODE=blank, "
                "or point DATABASE_URL at the demo database.")
    return None


def set_mark(kind):
    """Mark this database. Raises CommandError when the mark does not fit (see the module notes)."""
    from .models import DatabaseMark, Group

    name = connection.settings_dict["NAME"]
    if kind == BLANK:
        if not is_on():
            raise CommandError("Refusing: only blank mode (PORTAL_MODE=blank) may mark a database as blank.")
        if not name.endswith(BLANK_SUFFIX):
            raise CommandError(f"Refusing: the database {name!r} does not end with {BLANK_SUFFIX!r}.")
        if database_mark() != BLANK and Group.objects.exists():
            raise CommandError(f"Refusing: the database {name!r} already has groups in it, so it is not blank.")
    elif kind == DEMO:
        if is_on():
            raise CommandError("Refusing: blank mode never marks a database as the demo data.")
    else:
        raise CommandError(f"Unknown mark {kind!r}: use 'demo' or 'blank'.")
    DatabaseMark.objects.update_or_create(pk=1, defaults={"kind": kind})


def refuse_seeding(command_name):
    """Seed commands call this first: fake demo data never goes into the blank copy."""
    if is_on() or database_mark() == BLANK:
        raise CommandError(f"Refusing to run {command_name}: this is the blank database (blank mode). It stays empty "
                           "so the first run can be tested. Set PORTAL_MODE=demo to work with the demo data.")


@checks.register()
def check_database_mark(app_configs=None, **kwargs):
    """
    Stops runserver, migrate and the other commands when the mark and PORTAL_MODE disagree. Asks the database once
    per start; a database that is not reachable or not migrated yet is left to Django's own errors.
    """
    if getattr(settings, "TESTING", False):
        return []  # tests use their own empty database (and test mark_problem() directly)
    problem = mark_problem()
    if problem is None:
        return []
    return [checks.Error(problem, id="core.E002", hint="docs/first-run.md")]


def blank_mode_warning():
    """The warning shown on Setup and on the welcome page in blank mode (None otherwise)."""
    from django.utils.translation import gettext as _

    if not is_on():
        return None
    return _("This is a test copy (blank mode). Nothing here is real. Never enter real student, fee or salary "
             "data.")
