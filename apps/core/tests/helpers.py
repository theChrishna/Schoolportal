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
