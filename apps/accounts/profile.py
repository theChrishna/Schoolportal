"""
The profile menu (top right): one list, in one place, like apps/core/navigation.py.

Each item says what it is and when it applies to the person. The menu panel (templates/base.html) and the
"My account" page (templates/accounts/my_account.html) both draw from this list, so an item added here appears
in both. To add an item, add one line to ITEMS, for example:

    Item("activity", _("My activity"), "accounts:activity", "clock", hint=_("What you did here recently."))

Kinds:  "link"    a link to a page;
        "post"    a button that sends one small form (a change, or signing out);
        "choice"  one button for each possible value (the language, the appearance).
Nothing here reads another institute's data: the role line uses only the institute the person is working in.
"""

from dataclasses import dataclass, field

from django.conf import settings
from django.utils.functional import SimpleLazyObject
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _

from apps.accounts.appearance import theme_choices
from apps.core import access
from apps.core.roles import Role


def always(request):
    return True


def has_several_languages(request):
    return len(settings.LANGUAGES) > 1


def menu_is_wide(request):
    return not request.user.narrow_menu


def menu_is_narrow(request):
    return request.user.narrow_menu


def language_choices(request):
    """Every language in its own words ("English", "हिन्दी"), the current one marked."""
    from django.utils.translation import get_language_info

    current = get_language() or "en"
    return [{"value": code, "label": get_language_info(code)["name_local"], "lang": code,
             "current": code == current or current.startswith(code + "-")} for code, _name in settings.LANGUAGES]


@dataclass(frozen=True)
class Item:
    key: str
    label: str
    url_name: str
    icon: str  # a name from apps/core/icons.py ICONS
    kind: str = "link"
    visible: object = always  # request -> bool
    hint: str = ""  # one plain sentence, shown on the My account page
    post: tuple = ()  # for kind "post": ((field, value), ...)
    field: str = ""  # for kind "choice": the form field the chosen value is sent in
    choices: object = None  # for kind "choice": request -> [{"value", "label", "lang", "current"}]
    wide_only: bool = False  # means nothing on small screens (the narrow menu), hidden there
    return_here: bool = False  # send the current page address, so the person lands back where they were


ITEMS = (
    Item("language", _("Language"), "accounts:language", "languages", kind="choice", visible=has_several_languages,
         field="language", choices=language_choices, return_here=True, hint=_("The words on every screen.")),
    Item("appearance", _("Appearance"), "accounts:appearance", "sun-moon", kind="choice", field="theme",
         choices=theme_choices,
         return_here=True, hint=_("Light, dark, or the same as this computer. Printing is always light.")),
    Item("password", _("Change my password"), "accounts:change_password", "key-round",
         hint=_("Choose a password that only you know.")),
    Item("menu_narrow", _("Make the menu narrow"), "accounts:menu", "panel-left-close", kind="post",
         visible=menu_is_wide, post=(("narrow", "1"),), wide_only=True, return_here=True,
         hint=_("Shows only small pictures at the side. The full menu opens when you point at it.")),
    Item("menu_wide", _("Make the menu wide"), "accounts:menu", "panel-left-open", kind="post",
         visible=menu_is_narrow, post=(("narrow", "0"),), wide_only=True, return_here=True,
         hint=_("Shows the full menu with words, as before.")),
    Item("sign_out", _("Sign out"), "accounts:logout", "log-out", kind="post",
         hint=_("Leave the portal on this computer.")),
)


def build(request, items=ITEMS):
    """The items this person sees, ready for a template."""
    from django.urls import reverse

    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return []
    out = []
    for item in items:
        if not item.visible(request):
            continue
        out.append({
            "key": item.key, "label": item.label, "icon": item.icon, "kind": item.kind, "url": reverse(item.url_name),
            "hint": item.hint, "post": item.post, "field": item.field, "wide_only": item.wide_only,
            "return_here": item.return_here,
            "choices": item.choices(request) if item.choices else [],
        })
    return out


def summary(request):
    """Who is signed in: name, email, and the role at the place they are working (never another institute's)."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return None
    name = user.get_full_name().strip() or user.first_name or user.email
    tenant = getattr(request, "tenant", None)
    institute = tenant.institute if tenant is not None else None
    role_line = ""
    if institute is not None:
        if access.full_access_at(user, institute):
            roles = [str(_("System administrator in full access mode"))]
            place = institute.name
        else:
            roles = sorted(str(Role(r).label) for r in access.roles_at(user, institute))
            place = institute.group.name if roles == [str(Role.CHAIRMAN.label)] else institute.name
        role_line = ", ".join(roles + [place]) if roles else ""
    elif access.is_platform_admin(user):
        role_line = str(Role.PLATFORM_ADMIN.label)
    return {"name": name, "email": user.email, "role_line": role_line}


def profile(request):
    """Context processor: `profile_items` and `profile` (worked out only when a template uses them)."""
    return {"profile_items": SimpleLazyObject(lambda: build(request)),
            "profile": SimpleLazyObject(lambda: summary(request))}
