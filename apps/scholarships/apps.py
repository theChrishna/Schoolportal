from django.apps import AppConfig


class ScholarshipsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.scholarships"
    label = "scholarships"
    verbose_name = "Scholarships"

    def ready(self):
        from apps.students.services import STATUS_CHANGE_GUARDS

        from .services import refuse_added_by_mistake

        if refuse_added_by_mistake not in STATUS_CHANGE_GUARDS:
            STATUS_CHANGE_GUARDS.append(refuse_added_by_mistake)
