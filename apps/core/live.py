"""
Live search, live filters and suggestions (HTMX, self-hosted in static/vendor/htmx-<version>/).

One shared piece for every list:
- `live_list()` renders a list page, or only its results part for a live request.
- `templates/_live_form.html` (attributes for the filter form), `templates/_live_list.html` (the "N found" and
  "Searching…" lines plus the results box), `templates/_live_pages.html` (page links) and `static/js/live.js`.

A live request asks the SAME view as the full page, so the permission check and the institute filter are the same
code: the view does all its usual work and only the template at the end changes. History restores (Back) always get
the full page. Live requests only read: views that use this helper answer GET only for the list.
"""

from django.shortcuts import render
from django.utils.cache import patch_vary_headers

# Never kept in the page links ("Print", "Previous page") of a list.
NOT_KEPT = ("page", "print", "export", "download")


def is_live_request(request):
    return request.headers.get("HX-Request") == "true" and request.headers.get("HX-History-Restore-Request") != "true"


def querystring(request, drop=NOT_KEPT):
    params = request.GET.copy()
    for key in drop:
        params.pop(key, None)
    return params.urlencode()


def live_list(request, template, results_template, context, *, found=None, heading=None, allow_live=True,
              nothing_yet=False):
    """
    The full page (`template`, which includes `_live_list.html`), or for a live request only `results_template`.

    found:   the "12 students found" line, read out by screen readers when it changes.
    heading: the page heading, when it depends on the filters (e.g. "Fees due by 05-08-2026").
    allow_live=False: always the full page (for example the print view).
    nothing_yet: the list has no records at all, whatever the filters (not "nothing matches"). The page then shows
             {% empty_state %} (one sentence and the next action) instead of the search and the table.
    """
    live = allow_live and is_live_request(request)
    ctx = {"querystring": querystring(request), **context, "live": live, "results_template": results_template,
           "found": found, "heading": heading, "nothing_yet": nothing_yet}
    response = render(request, "_live_results.html" if live else template, ctx)
    patch_vary_headers(response, ["HX-Request"])  # the full page and the results part are cached apart
    return response


def suggestions(request, students, *, pick):
    """
    Suggestions under a box (Collect fees, a student picker in a form). Only suggests: the person must click a
    suggestion or press Enter on a highlighted one. `pick` is "go" (open the student's page) or "fill" (put the
    admission number in the box).
    """
    response = render(request, "_suggestions.html", {"students": students, "pick": pick})
    patch_vary_headers(response, ["HX-Request"])
    return response
