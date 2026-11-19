from django.apps import AppConfig


class TestAppConfig(AppConfig):
    """Test-only app with a small tenant model. Installed only when running tests."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core.tests.testapp"
    label = "core_testapp"
