"""
{% load staff_pages %}{% no_staff_yet as nothing_yet_staff %}: nobody is on the staff list of the active institute
yet, so the staff list, attendance, the monthly sheet and leave show one empty box instead of empty tables.
"""

from django import template

from apps.staff.models import StaffMember

register = template.Library()


@register.simple_tag
def no_staff_yet():
    return not StaffMember.objects.exists()
