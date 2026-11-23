"""
Live search and live filters (HTMX, self-hosted in static/vendor/htmx-<version>/).

A live request asks the SAME view as the full page, so permissions and the institute filter are the
same code. The view then answers with only the results part of the page. History restores (Back)
always get the full page.
"""


def is_live_request(request):
    return request.headers.get("HX-Request") == "true" and request.headers.get("HX-History-Restore-Request") != "true"
