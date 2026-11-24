from django import template

from apps.core import assets

register = template.Library()


@register.simple_tag
def fresh_static(name):
    """{% fresh_static 'css/site.css' %}: the static URL with ?v=<content hash> (apps/core/assets.py)."""
    return assets.fresh_static(name)
