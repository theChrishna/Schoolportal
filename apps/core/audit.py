"""
The audit log is written through one function: record().

    from apps.core import audit
    audit.record("access_granted", request=request, target=membership, changes={...})
"""

from . import access
from .models import AuditEvent
from .tenancy import get_current_institute

CURRENT = object()  # default: use the current institute


def _client_ip(request):
    # REMOTE_ADDR only. Trusting X-Forwarded-For needs proxy config (production step).
    return request.META.get("REMOTE_ADDR") or None


def record(
    action,
    *,
    request=None,
    actor=None,
    actor_email="",
    target=None,
    changes=None,
    institute=CURRENT,
    group=None,
):
    """
    Write one audit entry and return it.

    - actor: defaults to the signed-in user of `request`.
    - actor_email: snapshot of who acted; defaults to the actor's email. Use it for
      failed logins (the attempted email) or scripts ("system: seed_dev_data").
    - institute: defaults to the current institute (request or tenant_scope).
      Pass institute=None for actions not tied to an institute.
    - target: any model instance the action was about.
    - changes: a small JSON-able dict. Never put passwords or sensitive personal data here.

    Entries by the platform admin in full access mode are marked `full_access=True`.
    """
    if request is not None and actor is None:
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            actor = user

    if institute is CURRENT:
        institute = get_current_institute()
    if group is None and institute is not None:
        group = institute.group

    target_type = target_id = target_repr = ""
    if target is not None:
        target_type = f"{target._meta.app_label}.{target._meta.model_name}"
        target_id = str(target.pk)
        target_repr = str(target)[:200]

    return AuditEvent.objects.create(
        actor=actor,
        actor_email=(actor_email or (actor.email if actor else ""))[:254],
        group=group,
        institute=institute,
        action=action,
        target_type=target_type,
        target_id=target_id,
        target_repr=target_repr,
        changes=changes or {},
        ip_address=_client_ip(request) if request is not None else None,
        full_access=actor is not None and access.in_full_access_mode(actor),
    )
