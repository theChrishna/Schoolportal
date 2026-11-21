from django.test import TestCase
from django.urls import reverse

from apps.core.models import AuditEvent, Membership
from apps.core.roles import Role

from .helpers import World, make_user


class AccessPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.new_person = make_user("new.registrar@example.test")

    def grant_registrar(self):
        return self.client.post(
            reverse("core:access_grant"),
            {"email": "New.Registrar@example.test", "role": Role.REGISTRAR, "scope": f"i:{self.w.a.pk}"},
        )

    def test_platform_admin_grants_and_removes_access(self):
        self.client.force_login(self.w.platform)

        self.assertRedirects(self.grant_registrar(), reverse("core:access_list"))
        membership = Membership.objects.get(user=self.new_person, ended_at__isnull=True)
        self.assertEqual((membership.role, membership.institute), (Role.REGISTRAR, self.w.a))
        self.assertTrue(AuditEvent.objects.filter(action="access_granted", target_id=str(membership.pk)).exists())

        response = self.client.post(reverse("core:access_remove", args=[membership.pk]))
        self.assertRedirects(response, reverse("core:access_list"))
        membership.refresh_from_db()
        self.assertIsNotNone(membership.ended_at)  # ended, not deleted
        self.assertTrue(AuditEvent.objects.filter(action="access_removed", target_id=str(membership.pk)).exists())

    def test_role_must_match_scope(self):
        self.client.force_login(self.w.platform)
        response = self.client.post(
            reverse("core:access_grant"),
            {"email": self.new_person.email, "role": Role.REGISTRAR, "scope": f"g:{self.w.group.pk}"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Membership.objects.filter(user=self.new_person).exists())

    def test_chairman_can_view_own_group_but_not_change(self):
        self.client.force_login(self.w.chairman)
        response = self.client.get(reverse("core:access_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "head.a@example.test")
        self.assertNotContains(response, "Give someone access")
        self.assertNotContains(response, "platform@example.test")  # platform-wide roles hidden
        self.assertEqual(self.grant_registrar().status_code, 403)

    def test_chairman_does_not_see_other_groups(self):
        other_head = make_user("head.x@example.test")
        Membership.objects.create(user=other_head, role=Role.INSTITUTE_HEAD, institute=self.w.x)
        self.client.force_login(self.w.chairman)
        self.assertNotContains(self.client.get(reverse("core:access_list")), "head.x@example.test")

    def test_head_gets_403(self):
        self.client.force_login(self.w.head_a)
        self.assertEqual(self.client.get(reverse("core:access_list")).status_code, 403)
        self.assertEqual(self.grant_registrar().status_code, 403)

    def test_platform_admin_role_cannot_be_removed_from_page(self):
        self.client.force_login(self.w.platform)
        platform_membership = Membership.objects.get(user=self.w.platform)
        response = self.client.post(reverse("core:access_remove", args=[platform_membership.pk]))
        self.assertEqual(response.status_code, 403)
