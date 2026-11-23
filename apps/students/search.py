"""Finding students by name, admission number or phone number (Collect fees, student pickers in forms)."""

from django.db.models import Case, IntegerField, Prefetch, Q, Value, When

from .models import Relation, Student, StudentGuardian, StudentStatus


def find_students(q, limit=30):
    """
    Students of the current institute that match `q`, an exact admission number first. Never students added by
    mistake. Each has `father_links` (for the father's name) and the current class (`cur_class`, `cur_section`).
    """
    q = " ".join(q.split())[:100]
    if not q:
        return []
    students = (
        Student.objects.exclude(status=StudentStatus.ENTERED_IN_ERROR)
        .filter(Q(full_name__icontains=q) | Q(admission_number__icontains=q) | Q(phone__icontains=q)
                | Q(guardian_links__guardian__phone__icontains=q))
        .distinct()
        .annotate(exact=Case(When(admission_number__iexact=q, then=Value(0)), default=Value(1), output_field=IntegerField()))
        .with_class()
        .prefetch_related(Prefetch(
            "guardian_links",
            queryset=StudentGuardian.objects.filter(relation=Relation.FATHER).select_related("guardian"),
            to_attr="father_links",
        ))
        .order_by("exact", "full_name", "admission_number")
    )
    return list(students[:limit])
