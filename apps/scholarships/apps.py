from django.apps import AppConfig


class ScholarshipsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.scholarships"
    label = "scholarships"
    verbose_name = "Scholarships"

    def ready(self):
        from apps.exams.signals import CORRECTION_GUARDS, attendance_marked
        from apps.students.services import STATUS_CHANGE_GUARDS

        from .conditions import on_attendance_marked, refuse_mark_correction
        from .services import refuse_added_by_mistake

        if refuse_added_by_mistake not in STATUS_CHANGE_GUARDS:
            STATUS_CHANGE_GUARDS.append(refuse_added_by_mistake)
        if refuse_mark_correction not in CORRECTION_GUARDS:
            CORRECTION_GUARDS.append(refuse_mark_correction)
        attendance_marked.connect(on_attendance_marked, dispatch_uid="scholarships_attendance")
