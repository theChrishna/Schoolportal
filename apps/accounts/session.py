"""
Sign-in time limits for shared office computers:

- signed out after SESSION_IDLE_SECONDS without any activity (default 2 hours)
- never signed in for more than SESSION_MAX_SECONDS in total (default 12 hours)

The person sees a plain message on the sign-in page saying why.
"""

import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver
from django.shortcuts import redirect
from django.utils.http import urlencode
from django.utils.translation import gettext as _

SIGNED_IN_AT = "signed_in_at"
LAST_SEEN_AT = "last_seen_at"


@receiver(user_logged_in)
def remember_sign_in_time(sender, request, user, **kwargs):
    now = int(time.time())
    request.session[SIGNED_IN_AT] = now
    request.session[LAST_SEEN_AT] = now


class SessionTimeLimitMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            now = int(time.time())
            signed_in = request.session.get(SIGNED_IN_AT, now)
            last_seen = request.session.get(LAST_SEEN_AT, now)
            reason = None
            if now - signed_in > settings.SESSION_MAX_SECONDS:
                reason = _("For safety, everyone is signed out after %(hours)s hours. Please sign in again.") % {
                    "hours": settings.SESSION_MAX_SECONDS // 3600}
            elif now - last_seen > settings.SESSION_IDLE_SECONDS:
                reason = _("You were signed out because the portal was not used for %(hours)s hours. Please sign in again.") % {
                    "hours": settings.SESSION_IDLE_SECONDS // 3600}
            if reason:
                logout(request)
                messages.info(request, reason)
                return redirect(f"{settings.LOGIN_URL_PATH}?{urlencode({'next': request.get_full_path()})}")
            request.session.setdefault(SIGNED_IN_AT, signed_in)
            # Only write the session when the minute changes, not on every request.
            if now - last_seen >= 60:
                request.session[LAST_SEEN_AT] = now
        return self.get_response(request)
