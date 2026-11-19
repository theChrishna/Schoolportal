from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

from . import audit


@receiver(user_logged_in)
def log_login(sender, request, user, **kwargs):
    audit.record("login", request=request, actor=user, institute=None)


@receiver(user_logged_out)
def log_logout(sender, request, user, **kwargs):
    if user is not None:
        audit.record("logout", request=request, actor=user, institute=None)


@receiver(user_login_failed)
def log_login_failed(sender, credentials, request=None, **kwargs):
    # Django has already removed the password from `credentials`.
    # Hashing/masking this email is postponed (docs/LOCK-LATER.md).
    attempted = str(credentials.get("username") or credentials.get("email") or "")
    audit.record("login_failed", request=request, actor_email=attempted, institute=None)
