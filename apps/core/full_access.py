"""
Warnings about the platform admin's full access mode (PLATFORM_ADMIN_FULL_ACCESS).

The mode itself lives in apps/core/access.py. Here: what can be wrong with its settings, shown on the Data tools
page and by `manage.py check` (startup), so it is never left on by accident where real data could be.
"""

from django.conf import settings
from django.core import checks
from django.utils.translation import gettext as _


def setting_problems():
    """Problems that need no database (also used by the startup check)."""
    if not settings.PLATFORM_ADMIN_FULL_ACCESS:
        return []
    found = []
    if not settings.DEBUG:
        found.append(_("Full access mode is on, but the portal is not in development mode (DEBUG is off). "
                       "Turn PLATFORM_ADMIN_FULL_ACCESS off before any real data is entered."))
    if not settings.PLATFORM_ADMIN_FULL_ACCESS_GROUPS and not getattr(settings, "BLANK_MODE", False):
        found.append(_("Full access mode is on, but no group is named in PLATFORM_ADMIN_FULL_ACCESS_GROUPS, "
                       "so it covers nothing."))
    return found


def problems():
    """Every warning for the Data tools page, in plain words."""
    from .models import Group

    found = setting_problems()
    if not settings.PLATFORM_ADMIN_FULL_ACCESS or getattr(settings, "BLANK_MODE", False):
        return found  # blank mode covers every demo group of the blank database, without names
    groups = {g.slug: g for g in Group.objects.filter(slug__in=settings.PLATFORM_ADMIN_FULL_ACCESS_GROUPS)}
    for slug in settings.PLATFORM_ADMIN_FULL_ACCESS_GROUPS:
        group = groups.get(slug)
        if group is None:
            found.append(_("Full access mode names the group “%(slug)s”, but there is no group with that short name.")
                         % {"slug": slug})
        elif not group.is_demo:
            found.append(_("Full access mode names the group “%(name)s”, but this database does not mark it as a demo "
                           "group, so full access is blocked there. Never use full access mode with real data.")
                         % {"name": group.name})
        elif not group.is_active:
            found.append(_("Full access mode names the group “%(name)s”, but the group is switched off.") % {"name": group.name})
    return found


@checks.register(checks.Tags.security)
def check_full_access(app_configs=None, **kwargs):
    """`manage.py check` and runserver warn when the mode is on outside development."""
    return [checks.Warning(text, id="core.W001", hint="docs/roles-and-tenancy.md, platform admin full access mode")
            for text in setting_problems()]
