"""Small helpers that build FAKE groups, institutes, users and roles for tests."""

from django.contrib.auth import get_user_model

from apps.core.models import Group, Institute, Membership
from apps.core.roles import Role

PASSWORD = "fake-Test-pass-123"


def make_group(slug="demo"):
    return Group.objects.create(name=f"{slug.title()} Group", slug=slug)


def make_institute(group, code):
    return Institute.objects.create(group=group, name=f"Institute {code}", code=code)


def make_user(email):
    return get_user_model().objects.create_user(email=email, password=PASSWORD)


def grant(user, role, *, group=None, institute=None):
    if institute is not None:
        group = institute.group
    return Membership.objects.create(user=user, role=role, group=group, institute=institute)


class World:
    """
    Two institutes (A, B) in one group, and one institute (X) in another group.
    One person per role, plus an accountant who works at both A and B.
    """

    def __init__(self):
        self.group = make_group("demo")
        self.a = make_institute(self.group, "A")
        self.b = make_institute(self.group, "B")
        self.other_group = make_group("other")
        self.x = make_institute(self.other_group, "X")

        self.platform = make_user("platform@example.test")
        grant(self.platform, Role.PLATFORM_ADMIN)
        self.chairman = make_user("chairman@example.test")
        grant(self.chairman, Role.CHAIRMAN, group=self.group)
        self.head_a = make_user("head.a@example.test")
        grant(self.head_a, Role.INSTITUTE_HEAD, institute=self.a)
        self.hr_a = make_user("hr.a@example.test")
        grant(self.hr_a, Role.HR, institute=self.a)
        self.accountant_both = make_user("accountant.both@example.test")
        grant(self.accountant_both, Role.ACCOUNTANT, institute=self.a)
        grant(self.accountant_both, Role.ACCOUNTANT, institute=self.b)


# --- FAKE academic year, classes and students (call inside tenant_scope) ----------------------------


def school_year(name="2026-27", current=True):
    """The FAKE year used by tests (dates chosen for tests only)."""
    import datetime

    from apps.academics.models import AcademicYear

    start = int(name[:4])
    year, _new = AcademicYear.objects.get_or_create(name=name, defaults={
        "start_date": datetime.date(start, 6, 1), "end_date": datetime.date(start + 1, 5, 31), "is_current": False})
    if current and not year.is_current:
        AcademicYear.objects.filter(is_current=True).update(is_current=False)
        year.is_current = True
        year.save()
    return year


def school_class(name, section=None):
    from apps.academics.models import SchoolClass, Section

    c = SchoolClass.objects.filter(name=name).first() or SchoolClass.objects.create(name=name)
    s = Section.objects.get_or_create(school_class=c, name=section)[0] if section else None
    return c, s


def make_student(class_name="BA Year 1", section=None, year=None, **fields):
    """A FAKE student put in a class for the (current) test year."""
    from apps.academics.services import enrol
    from apps.students.models import Student

    student = Student.objects.create(**fields)
    if class_name:
        c, s = school_class(class_name, section)
        enrol(student=student, year=year or school_year(), school_class=c, section=s)
    return student


def make_exam(name, start_date, class_names=("BA Year 1",), year=None):
    from apps.exams.models import Exam

    exam = Exam.objects.create(name=name, academic_year=year or school_year(), start_date=start_date)
    exam.classes.set([school_class(n)[0] for n in class_names])
    return exam
