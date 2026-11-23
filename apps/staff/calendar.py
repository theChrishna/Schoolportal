"""
Working days and holidays of the institute.

A day is one of: a working day, a holiday (Holiday list), or a weekly day off (WorkingWeek rule in force
on that day). With no rule saved, the default is Monday to Saturday, Sunday off (a setting: see docs/staff.md).
"""

import calendar
import datetime

from django.utils.translation import gettext as _

from .models import Holiday, WorkingWeek

DEFAULT_WEEKDAYS = [0, 1, 2, 3, 4]  # Monday to Friday; Saturday follows `saturdays`; Sunday (6) off
WEEKDAY_NAMES = [_("Monday"), _("Tuesday"), _("Wednesday"), _("Thursday"), _("Friday"), _("Saturday"), _("Sunday")]

WORKING, HOLIDAY, OFF = "working", "holiday", "off"


class _Default:
    effective_from = datetime.date.min
    weekdays = DEFAULT_WEEKDAYS
    saturdays = WorkingWeek.Saturdays.ALL


def _rules():
    return list(WorkingWeek.objects.order_by("-effective_from")) + [_Default()]


def rule_on(day, rules=None):
    for rule in rules if rules is not None else _rules():
        if rule.effective_from <= day:
            return rule
    return _Default()


def _weekly_off(day, rule):
    """None if the weekday is a working day under `rule`, else a word saying why it is off."""
    wd = day.weekday()
    if wd == 5:  # Saturday
        if rule.saturdays == WorkingWeek.Saturdays.NONE:
            return _("Saturday")
        nth = (day.day - 1) // 7 + 1
        if rule.saturdays == WorkingWeek.Saturdays.SECOND_FOURTH_OFF and nth in (2, 4):
            return _("2nd Saturday") if nth == 2 else _("4th Saturday")
        return None
    return None if wd in rule.weekdays else str(WEEKDAY_NAMES[wd])


def day_kind(day, rules=None, holidays=None):
    """(WORKING | HOLIDAY | OFF, words)."""
    holidays = holidays if holidays is not None else {h.day: h.name for h in Holiday.objects.filter(day=day)}
    if day in holidays:
        return HOLIDAY, holidays[day]
    off = _weekly_off(day, rule_on(day, rules))
    return (OFF, off) if off else (WORKING, "")


def month_days(year, month):
    """[(date, kind, words)] for every day of a month, with two queries."""
    first = datetime.date(year, month, 1)
    last = first.replace(day=calendar.monthrange(year, month)[1])
    holidays = {h.day: h.name for h in Holiday.objects.filter(day__range=(first, last))}
    rules = _rules()
    out = []
    day = first
    while day <= last:
        kind, words = day_kind(day, rules, holidays)
        out.append((day, kind, words))
        day += datetime.timedelta(days=1)
    return out


def describe(rule):
    """'Monday to Saturday; Sunday off' style words for a rule."""
    days = [str(WEEKDAY_NAMES[d]) for d in sorted(rule.weekdays)]
    sat = {WorkingWeek.Saturdays.ALL: _("every Saturday"), WorkingWeek.Saturdays.SECOND_FOURTH_OFF:
           _("Saturdays except the 2nd and 4th"), WorkingWeek.Saturdays.NONE: ""}[rule.saturdays]
    parts = days + ([str(sat)] if sat else [])
    return ", ".join(parts)
