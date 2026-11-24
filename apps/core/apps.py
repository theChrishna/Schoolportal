from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"
    label = "core"
    verbose_name = "Core"

    def ready(self):
        from . import full_access, signals  # noqa: F401  (startup check; audit log receivers)
        from .fields import use_plain_error_messages

        use_plain_error_messages()
