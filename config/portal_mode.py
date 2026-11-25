"""
Portal mode: the demo data (normal) or a blank database for testing the first run (docs/first-run.md).

One line in .env chooses it: PORTAL_MODE=demo (the default) or PORTAL_MODE=blank. Blank mode uses a separate
database (the normal name + "_blank") and a separate document bucket, so the demo data is never touched.
Blank mode is for development only: it refuses to start when DEBUG is off.
"""

from django.core.exceptions import ImproperlyConfigured

DEMO, BLANK = "demo", "blank"
BLANK_SUFFIX = "_blank"


def blank_name(name, joiner="_"):
    """The blank copy's name for a database or bucket name ("institute" → "institute_blank")."""
    suffix = joiner + BLANK
    return name if name.endswith(suffix) else name + suffix


def resolve(mode, *, debug, database_name, bucket):
    """
    Return (blank_mode, database_name, bucket) for PORTAL_MODE `mode`.
    Raises ImproperlyConfigured for an unknown mode, or for blank mode outside development.
    """
    mode = (mode or DEMO).strip().lower()
    if mode not in (DEMO, BLANK):
        raise ImproperlyConfigured(f"PORTAL_MODE must be 'demo' or 'blank', not {mode!r}.")
    if mode == DEMO:
        return False, database_name, bucket
    if not debug:
        raise ImproperlyConfigured(
            "PORTAL_MODE=blank is for development only, but DJANGO_DEBUG is off. "
            "Blank mode must never be used in production (docs/LOCK-LATER.md).")
    return True, blank_name(database_name), blank_name(bucket, "-")
