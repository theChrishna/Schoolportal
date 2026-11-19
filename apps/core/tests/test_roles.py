from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.core import access
from apps.core.middleware import SESSION_KEY
from apps.core.models import AuditEvent, Membership
from apps.core.roles import Perm, Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.testapp.models import Note

from .helpers import World, grant, make_user


class RoleCheckTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()

    def test_head_works_only_in_own_institute(self):
        w = self.w
        self.assertEqual(list(access.user_institutes(w.head_a)), [w.a])
        self.assertTrue(access.can(w.head_a, Perm.STUDENTS_VIEW, w.a))
        self.assertFalse(access.can(w.head_a, Perm.STUDENTS_VIEW, w.b))

    def test_chairman_covers_every_institute_in_own_group_only(self):
        w = self.w
        self.assertEqual(set(access.user_institutes(w.chairman)), {w.a, w.b})
        self.assertTrue(access.can(w.chairman, Perm.PAYROLL_APPROVE, w.b))
        self.assertFalse(access.can(w.chairman, Perm.STUDENTS_VIEW, w.x))

    def test_key_denials(self):
        w = self.w
        self.assertFalse(access.can(w.hr_a, Perm.SCHOLARSHIPS_VIEW, w.a))
        self.assertFalse(access.can(w.accountant_both, Perm.PAYROLL_VIEW, w.a))
        self.assertTrue(access.can(w.accountant_both, Perm.DOCUMENTS_UPLOAD, w.a))
        # Platform admin: no institute, no student data, even as Django superuser.
        w.platform.is_superuser = True
        self.assertEqual(list(access.user_institutes(w.platform)), [])
        self.assertFalse(access.can(w.platform, Perm.STUDENTS_VIEW, w.a))
        self.assertTrue(access.has_platform_perm(w.platform, Perm.ACCESS_MANAGE))

    def test_ended_membership_gives_no_access(self):
        w = self.w
        Membership.objects.get(user=w.head_a).end(ended_by=w.platform)
        self.assertEqual(list(access.user_institutes(w.head_a)), [])
        self.assertFalse(access.can(w.head_a, Perm.STUDENTS_VIEW, w.a))

    def test_database_rejects_role_at_wrong_scope(self):
        user = make_user("someone@example.test")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Membership.objects.create(user=user, role=Role.INSTITUTE_HEAD, group=self.w.group)
        with self.assertRaises(IntegrityError), transaction.atomic():
            grant(user, Role.CHAIRMAN, institute=self.w.a)


@override_settings(ROOT_URLCONF="apps.core.tests.testapp.urls")
class InstituteSwitchingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        with tenant_scope(cls.w.a):
            Note.objects.create(title="A1")
        with tenant_scope(cls.w.b):
            Note.objects.create(title="B1")

    def test_single_institute_user_is_put_in_it_automatically(self):
        self.client.force_login(self.w.head_a)
        self.assertEqual(self.client.get("/test-notes/").content, b"A1")

    def test_head_cannot_switch_to_another_institute(self):
        self.client.force_login(self.w.head_a)
        response = self.client.post(reverse("core:select_institute"), {"institute": self.w.b.pk})
        self.assertEqual(response.status_code, 403)
        self.assertTrue(AuditEvent.objects.filter(action="access_denied", actor=self.w.head_a).exists())

    def test_tampered_session_institute_is_ignored(self):
        self.client.force_login(self.w.head_a)
        session = self.client.session
        session[SESSION_KEY] = self.w.b.pk
        session.save()
        self.assertEqual(self.client.get("/test-notes/").content, b"A1")

    def test_two_institute_accountant_chooses_then_switches(self):
        self.client.force_login(self.w.accountant_both)
        self.assertRedirects(self.client.get("/"), reverse("core:select_institute"))
        self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
        self.assertEqual(self.client.get("/test-notes/").content, b"A1")
        self.client.post(reverse("core:select_institute"), {"institute": self.w.b.pk})
        self.assertEqual(self.client.get("/test-notes/").content, b"B1")
        self.assertEqual(AuditEvent.objects.filter(action="institute_switched").count(), 2)

    def test_chairman_can_use_both_institutes(self):
        self.client.force_login(self.w.chairman)
        self.client.post(reverse("core:select_institute"), {"institute": self.w.b.pk})
        self.assertEqual(self.client.get("/test-notes/").content, b"B1")

    def test_role_without_permission_gets_403(self):
        self.client.force_login(self.w.hr_a)  # HR has no students.view
        self.assertEqual(self.client.get("/test-notes/").status_code, 403)

    def test_platform_admin_sees_no_tenant_data(self):
        self.client.force_login(self.w.platform)
        self.assertEqual(self.client.get("/test-notes/").status_code, 403)
