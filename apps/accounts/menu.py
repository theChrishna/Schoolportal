"""
Each person's choice of sidebar: full width (the default) or a narrow strip of icons that opens over the page on
hover, Tab or a click (templates/base.html, static/js/menu.js). Saved on the user record, like the language, so it
follows the person on shared office computers.
"""

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseRedirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST


@require_POST
@login_required
def set_menu(request):
    next_url = request.POST.get("next", "/")
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        next_url = "/"
    choice = request.POST.get("narrow")
    if choice in ("0", "1"):
        request.user.narrow_menu = choice == "1"
        request.user.save(update_fields=["narrow_menu"])
    return HttpResponseRedirect(next_url)
