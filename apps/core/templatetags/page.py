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


# --- Empty lists (docs/ui-guidelines.md "Empty lists") -----------------------------------------------------------
#
#     {% empty_state url=add_url label=_("Add a student") perm="students.edit" %}
#       {% translate "No students yet. Add them one by one, or move in a whole list from Setup." %}
#     {% endempty_state %}
#
#     {% no_match %}   or   {% no_match _("No staff match your search.") %}
#
# empty_state: the list has nothing at all yet. One plain sentence, and the ONE next action as a button, shown only
# to people who may do it (perm: a permission in the active institute; "platform:<perm>" for a platform permission;
# left out = everyone who can see the page). Rendered by templates/_empty.html, marked data-empty="nothing-yet".
# no_match: there are records, but the search or filters left none; offers "Clear the search" (the page's own
# address without the search). Rendered by templates/_no_match.html, marked data-empty="no-match".


def _allowed(request, perm):
    if not perm:
        return True
    if request is None:
        return False
    if perm.startswith("platform:"):
        from apps.core.access import has_platform_perm

        return has_platform_perm(request.user, perm.removeprefix("platform:"))
    tenant = getattr(request, "tenant", None)
    return tenant is not None and tenant.can(perm)


class EmptyStateNode(template.Node):
    def __init__(self, options, nodelist):
        self.options, self.nodelist = options, nodelist

    def render(self, context):
        values = {name: value.resolve(context) for name, value in self.options.items()}
        request = context.get("request")
        show_action = bool(values.get("url")) and _allowed(request, values.get("perm") or "")
        return render_to_string("_empty.html", {
            "text": mark_safe(self.nodelist.render(context).strip()),
            "url": values.get("url") if show_action else "",
            "label": values.get("label") or "",
        }, request=request)


@register.tag
def empty_state(parser, token):
    options = {}
    for bit in token.split_contents()[1:]:
        name, sep, value = bit.partition("=")
        if not sep or name not in ("url", "label", "perm"):
            raise template.TemplateSyntaxError(f"{{% empty_state %}}: unknown option {bit!r}.")
        options[name] = parser.compile_filter(value)
    nodelist = parser.parse(("endempty_state",))
    parser.delete_first_token()
    return EmptyStateNode(options, nodelist)


@register.simple_tag(takes_context=True)
def no_match(context, text=""):
    request = context.get("request")
    return render_to_string("_no_match.html", {"text": text, "clear": request.path if request else ""},
                            request=request)
