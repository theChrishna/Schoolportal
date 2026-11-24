"""
Rules that need a different person, and the one way past them.

Everyone is always held to these rules, except the platform admin in full access mode (PLATFORM_ADMIN_FULL_ACCESS,
apps/core/access.py), who may go past one by ticking "I confirm I am doing this on purpose". Each time is written
to the activity log as `same_person_rule_overridden`, with the rule's name.

The rules in the code (keep this list, docs/roles-and-tenancy.md and the tests up to date):
  - AGREED_FEE: nobody approves or refuses a fee they agreed at admission themselves
    (apps/fees/agreements.py decision_refusal; approve, refuse).
  - CASH_COUNT: nobody counts a cash close they handed over themselves (apps/finance/cash.py count_refusal; count).
  - OWN_LEAVE: nobody approves or refuses their own leave (apps/staff/leave.py decision_refusal; approve, refuse).

Rules not built yet (docs/LOCK-LATER.md) must use this module too when they are built.
"""

from django import forms
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from . import access, audit
from .tenancy import get_current_institute

AGREED_FEE = "fees.decide_own_agreed_fee"
CASH_COUNT = "finance.count_own_cash_close"
OWN_LEAVE = "staff.decide_own_leave"

FIELD = "on_purpose"
LABEL = gettext_lazy("I confirm I am doing this on purpose")


def may_go_past(user, institute=None):
    """True only for the platform admin in full access mode in this institute (the current one by default)."""
    return access.full_access_at(user, institute or get_current_institute())


def refusal(user, message, *, on_purpose=False):
    """
    Call when a different-person rule is hit. Returns the message to refuse with, or None to go ahead.
    Everyone else always gets `message`. The admin in full access mode gets None if the box was ticked,
    otherwise `message` plus how to go ahead.
    """
    if not may_go_past(user):
        return message
    if on_purpose:
        return None
    return _("%(rule)s In full access mode you may still go ahead: tick “I confirm I am doing this on purpose”.") % {
        "rule": message}


def ticked(request):
    """The box was ticked on this form (a plain check box, or a Django form field kept through a check step)."""
    return request.POST.get(FIELD) in {"1", "on", "True"}


def field():
    """The tick box as a form field, for forms built with Django forms."""
    return forms.BooleanField(label=LABEL, required=False)


def record(request, rule, target, **changes):
    """Write the override to the activity log (call after the action itself succeeded)."""
    audit.record("same_person_rule_overridden", request=request, target=target, changes={"rule": rule, **changes})
