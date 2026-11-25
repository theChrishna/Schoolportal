"""
{% load money_pages %}{% no_money_yet as nothing_yet %}: no payment was ever taken in the active institute, so the
money pages (collections, today's money, cheques, refunds, handing over, counting, paying in) show one empty box
instead of empty tables and zero totals.
"""

from django import template

from apps.finance.models import Payment

register = template.Library()


@register.simple_tag
def no_money_yet():
    return not Payment.objects.exists()
