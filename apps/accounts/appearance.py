"""
Each person's appearance: Light (the default), Dark, or Match my computer. Saved on the user record, like the language
and the menu width, so it follows the person on shared office computers.

templates/base.html writes the choice on the <html> tag (data-theme); static/css/site.css has one list of dark colours
for it (docs/design-reference.md "Dark mode"); static/js/theme.js turns "Match my computer" into light or dark before
the page is drawn (without scripts it stays light). Paper is always light.
"""

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseRedirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

THEMES = ("light", "dark", "system")


def theme_choices(request):
    """For the profile menu: each choice, the current one marked."""
    current = request.user.theme
    return [{"value": value, "label": label, "lang": "", "current": value == current}
            for value, label in request.user._meta.get_field("theme").choices]


@require_POST
@login_required
def set_theme(request):
    next_url = request.POST.get("next", "/")
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        next_url = "/"
    choice = request.POST.get("theme")
    if choice in THEMES:
        request.user.theme = choice
        request.user.save(update_fields=["theme"])
    return HttpResponseRedirect(next_url)
