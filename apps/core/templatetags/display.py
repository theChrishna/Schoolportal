"""Display helpers for templates: {% load display %}."""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django import template

register = template.Library()


@register.filter
def inr(value):
    """Money as ₹ with Indian digit grouping: 1234567.5 -> ₹12,34,567.50"""
    if value in (None, ""):
        return "—"
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return value
    sign = "-" if amount < 0 else ""
    rupees, paise = f"{abs(amount):.2f}".split(".")
    if len(rupees) > 3:
        head, last3 = rupees[:-3], rupees[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        rupees = ",".join(groups) + "," + last3
    return f"{sign}₹{rupees}.{paise}"


@register.filter
def get_field(form, name):
    """{% with field=form|get_field:"name" %}: a form field by name."""
    return form[name]


@register.filter
def sub(value, other):
    """value - other (money in templates)."""
    try:
        return Decimal(str(value)) - Decimal(str(other))
    except (InvalidOperation, ValueError):
        return value


@register.filter
def difference(value):
    """An agreed fee against the standard, in words: ₹5,000.00 less / ₹1,000.00 more / —"""
    from django.utils.translation import gettext

    try:
        value = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return "—"
    if not value:
        return "—"
    return (gettext("%(amount)s less") if value < 0 else gettext("%(amount)s more")) % {"amount": inr(abs(value))}
