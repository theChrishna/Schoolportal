"""
{% load icons %}{% icon "users" %}: one Lucide icon from the self-hosted sprite (apps/core/icons.py).

Always put the words next to it: the icon is hidden from screen readers and never stands alone.
"""

from django import template
from django.utils.html import format_html

from apps.core.icons import ICONS, sprite_url

register = template.Library()


@register.simple_tag
def icon(name, css_class=""):
    if name not in ICONS:
        raise template.TemplateSyntaxError(f'Unknown icon "{name}". Add it to ICONS in apps/core/icons.py first.')
    return format_html(
        '<svg class="icon{}" aria-hidden="true" focusable="false" width="20" height="20" fill="none" '
        'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        '<use href="{}#{}"></use></svg>',
        f" {css_class}" if css_class else "", sprite_url(), name,
    )
