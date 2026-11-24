"""
The page title area (docs/design-reference.md, layout step 5): one shared piece for every page.

    {% load page %}
    {% page_title _("Students") back=url back_label=_("Students") heading_id="list-heading" %}
      {% lead %}One line that says what the page is for.
      {% actions %}<a class="button button-inline" href="...">Add a student</a>
    {% endpage_title %}

- title: the page's only <h1>.
- back / back_label: a back link in words ("← Students"); left out when there is no back address.
- {% lead %}: one quiet line under the title (optional; may hold markup, e.g. a status word).
- {% actions %}: the page's main action first, others as quieter buttons (optional). Hidden on paper.
Rendered by templates/_page_title.html.
"""

from django import template
from django.template.loader import render_to_string
from django.utils.safestring import mark_safe

register = template.Library()

SECTIONS = ("lead", "actions")


class PageTitleNode(template.Node):
    def __init__(self, title, options, sections):
        self.title, self.options, self.sections = title, options, sections

    def render(self, context):
        values = {name: value.resolve(context) for name, value in self.options.items()}
        # Already rendered (and escaped) by the template engine, so safe to place as they are.
        parts = {name: mark_safe(nodelist.render(context).strip()) for name, nodelist in self.sections.items()}
        return render_to_string("_page_title.html", {
            "title": self.title.resolve(context),
            "back": values.get("back") or "",
            "back_label": values.get("back_label") or "",
            "heading_id": values.get("heading_id") or "",
            "lead": parts.get("lead", ""),
            "actions": parts.get("actions", ""),
        }, request=context.get("request"))


@register.tag
def page_title(parser, token):
    bits = token.split_contents()
    if len(bits) < 2:
        raise template.TemplateSyntaxError("{% page_title %} needs the title first.")
    title = parser.compile_filter(bits[1])
    options = {}
    for bit in bits[2:]:
        name, sep, value = bit.partition("=")
        if not sep or name not in ("back", "back_label", "heading_id"):
            raise template.TemplateSyntaxError(f"{{% page_title %}}: unknown option {bit!r}.")
        options[name] = parser.compile_filter(value)

    sections = {}
    current = None
    while True:
        nodelist = parser.parse(SECTIONS + ("endpage_title",))
        if current is None:
            if nodelist.render(template.Context()).strip():
                raise template.TemplateSyntaxError("{% page_title %}: put content after {% lead %} or {% actions %}.")
        else:
            sections[current] = nodelist
        tag = parser.next_token().contents.split()[0]
        if tag == "endpage_title":
            break
        if tag in sections:
            raise template.TemplateSyntaxError(f"{{% page_title %}}: {{% {tag} %}} appears twice.")
        current = tag
    return PageTitleNode(title, options, sections)


@register.simple_tag
def concat(*parts):
    """{% concat url "?year=" year.pk as back_url %}: join values into one string (for addresses with a query)."""
    return "".join(str(part) for part in parts)
