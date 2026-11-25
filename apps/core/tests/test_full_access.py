"""
Platform admin full access mode (PLATFORM_ADMIN_FULL_ACCESS, apps/core/access.py).

On: the platform admin can use every screen and action in the named demo groups, like the chairman; other groups
stay invisible; everything is marked in the activity log. Off (the default): the old limited behaviour.
"""

from django.core import checks
from django.test import TestCase, override_settings
from django.urls import URLPattern, URLResolver, get_resolver, reverse

from apps.core import access
from apps.core.models import AuditEvent, Group
from apps.core.roles import ALL_PERMISSIONS, Perm, Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import World
from apps.core.tests.testapp.models import Note
from apps.documents.access import categories_for
from apps.documents.access import ALL_CATEGORIES

FULL = override_settings(PLATFORM_ADMIN_FULL_ACCESS=True, PLATFORM_ADMIN_FULL_ACCESS_GROUPS=["demo"])
OFF = override_settings(PLATFORM_ADMIN_FULL_ACCESS=False, PLATFORM_ADMIN_FULL_ACCESS_GROUPS=["demo"])


def mark_demo(*groups):
    for group in groups:
        group.is_demo = True
        group.save(update_fields=["is_demo"])


def as_admin(test, institute=None):
    """Sign in as the platform admin and choose the institute (A by default)."""
    test.client.force_login(test.w.platform)
    test.client.post(reverse("core:select_institute"), {"institute": (institute or test.w.a).pk})


def screens_without_arguments():
    """Every named page of the portal that needs no id in its address (not the Django admin or sign-out)."""
    found = []

    def walk(patterns, namespace):
        for p in patterns:
            if isinstance(p, URLResolver):
                if p.namespace == "admin":
                    continue
                walk(p.url_patterns, f"{namespace}{p.namespace}:" if p.namespace else namespace)
            elif isinstance(p, URLPattern) and p.name and not p.pattern.converters and "(?P" not in str(p.pattern):
                found.append(f"{namespace}{p.name}")

    walk(get_resolver().url_patterns, "")
    skip = {"accounts:logout", "accounts:login", "test_notes"}
    return sorted(n for n in set(found) if n not in skip)


@override_settings(ROOT_URLCONF="apps.core.tests.testapp.urls")
class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        mark_demo(cls.w.group, cls.w.other_group)  # both FAKE; only "demo" is named in the setting
        for institute, text in ((cls.w.a, "A1"), (cls.w.b, "B1"), (cls.w.x, "X1")):
            with tenant_scope(institute):
                Note.objects.create(title=text)


class OffTests(Base):
    """The default: the platform admin has the old limited access."""

    def test_off_by_default(self):
        from django.conf import settings

        self.assertFalse(settings.PLATFORM_ADMIN_FULL_ACCESS)  # tests start with it off whatever .env says
        self.assertFalse(access.user_institutes(self.w.platform).exists())
        self.assertEqual(access.permissions_at(self.w.platform, self.w.a), frozenset())
        self.assertFalse(access.full_access_at(self.w.platform, self.w.a))

    @OFF
    def test_admin_sees_no_tenant_data_and_no_banner(self):
        self.client.force_login(self.w.platform)
        self.assertEqual(self.client.get("/test-notes/").status_code, 403)
        home = self.client.get(reverse("home"))
        self.assertNotContains(home, "Full access mode")
        self.assertContains(home, "You don't see student, fee or salary information.")
        for name in ("students:list", "staff:list", "fees:due", "scholarships:list", "finance:collections"):
            self.assertIn(self.client.get(reverse(name)).status_code, (302, 403), name)
        self.assertFalse(AuditEvent.objects.filter(action="full_access_started").exists())

    @override_settings(PLATFORM_ADMIN_FULL_ACCESS=True, PLATFORM_ADMIN_FULL_ACCESS_GROUPS=[])
    def test_on_with_no_group_named_covers_nothing(self):
        self.assertFalse(access.user_institutes(self.w.platform).exists())
        self.assertFalse(access.in_full_access_mode(self.w.platform))


@FULL
class OnTests(Base):
    def test_every_permission_at_every_institute_of_the_group(self):
        institute_perms = ALL_PERMISSIONS - {Perm.ACCESS_MANAGE}
        for institute in (self.w.a, self.w.b):
            self.assertEqual(access.permissions_at(self.w.platform, institute), institute_perms)
            self.assertEqual(categories_for(self.w.platform, institute, Perm.DOCUMENTS_VIEW), ALL_CATEGORIES)
        self.assertTrue(access.has_platform_perm(self.w.platform, Perm.ACCESS_MANAGE))  # still from the platform role
        self.assertEqual(set(access.user_institutes(self.w.platform)), {self.w.a, self.w.b})
        self.assertEqual(list(access.groups_with_perm(self.w.platform, Perm.COMBINED_VIEW)), [self.w.group])

    def test_other_groups_are_never_visible(self):
        self.assertEqual(access.roles_at(self.w.platform, self.w.x), set())
        self.assertNotIn(self.w.x, access.user_institutes(self.w.platform))
        self.client.force_login(self.w.platform)
        self.assertEqual(self.client.post(reverse("core:select_institute"), {"institute": self.w.x.pk}).status_code, 403)
        as_admin(self, self.w.a)
        self.assertEqual(self.client.get("/test-notes/").content, b"A1")
        combined = self.client.get(reverse("dashboards:combined"))
        self.assertContains(combined, self.w.a.name)
        self.assertNotContains(combined, self.w.x.name)

    def test_a_group_not_marked_as_demo_is_blocked_and_warned(self):
        Group.objects.filter(pk=self.w.group.pk).update(is_demo=False)
        self.assertFalse(access.user_institutes(self.w.platform).exists())
        self.client.force_login(self.w.platform)
        self.assertEqual(self.client.get("/test-notes/").status_code, 403)
        page = self.client.get(reverse("core:data_tools"))
        self.assertContains(page, "Check full access mode")
        self.assertContains(page, "does not mark it as a demo group, so full access is blocked there")
        self.assertNotContains(self.client.get(reverse("home")), "Full access mode</strong>")

    @override_settings(PLATFORM_ADMIN_FULL_ACCESS_GROUPS=["demo", "missing"])
    def test_a_named_group_that_does_not_exist_is_warned(self):
        self.client.force_login(self.w.platform)
        self.assertContains(self.client.get(reverse("core:data_tools")), "there is no group with that short name")

    @override_settings(DEBUG=True)
    def test_no_warning_when_all_is_well(self):
        as_admin(self)
        self.assertNotContains(self.client.get(reverse("core:data_tools")), "Check full access mode")

    def test_banner_for_the_admin_only(self):
        as_admin(self)
        home = self.client.get(reverse("home"))
        self.assertContains(home, "Full access mode")
        self.assertContains(home, "You can see and change everything in Demo Group.")
        self.assertContains(home, "System administrator in full access mode")
        self.client.force_login(self.w.chairman)
        self.assertNotContains(self.client.get(reverse("core:select_institute")), "Full access mode")

    def test_turning_it_off_ends_access_at_once(self):
        as_admin(self)
        self.assertEqual(self.client.get("/test-notes/").status_code, 200)
        with override_settings(PLATFORM_ADMIN_FULL_ACCESS=False):
            self.assertEqual(self.client.get("/test-notes/").status_code, 403)
            self.assertNotContains(self.client.get(reverse("home")), "Full access mode")

    def test_every_screen_opens_as_for_the_chairman(self):
        """Every page without an id in its address answers the admin exactly as it answers the chairman."""
        names = screens_without_arguments()
        self.assertGreater(len(names), 40)
        answers = {}
        for who in (self.w.chairman, self.w.platform):
            self.client.force_login(who)
            self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
            answers[who] = {n: self.client.get(reverse(n)).status_code for n in names}
        differences = {n: (answers[self.w.chairman][n], answers[self.w.platform][n]) for n in names
                       if answers[self.w.chairman][n] != answers[self.w.platform][n]}
        # Giving access and adding people stay the platform admin's own job (not the chairman's), as before; the
        # welcome page of a new portal is the platform admin's only (here it forwards, as the group exists).
        self.assertEqual(differences, {"core:access_grant": (403, 200), "core:access_add_person": (403, 200),
                                       "core:welcome": (403, 302)})
        self.assertNotIn(403, answers[self.w.platform].values())
        self.assertNotIn(500, answers[self.w.platform].values())

    def test_the_activity_log_marks_full_access(self):
        as_admin(self, self.w.b)
        started = AuditEvent.objects.filter(action="full_access_started")
        self.assertEqual(started.count(), 1)
        self.assertEqual(started.get().changes, {"groups": ["demo"]})
        self.assertTrue(started.get().full_access)
        switched = AuditEvent.objects.filter(action="institute_switched", actor=self.w.platform).latest("occurred_at")
        self.assertTrue(switched.full_access)
        self.client.get(reverse("home"))
        self.assertEqual(started.count(), 1)  # once per sign-in
        # Everyone else, and the admin with the mode off, are not marked.
        self.client.force_login(self.w.chairman)
        self.client.post(reverse("core:select_institute"), {"institute": self.w.b.pk})
        chairman = AuditEvent.objects.filter(action="institute_switched", actor=self.w.chairman).latest("occurred_at")
        self.assertFalse(chairman.full_access)
        with override_settings(PLATFORM_ADMIN_FULL_ACCESS=False):
            from apps.core import audit

            self.assertFalse(audit.record("test_action", actor=self.w.platform, institute=None).full_access)


class StartupCheckTests(TestCase):
    @override_settings(PLATFORM_ADMIN_FULL_ACCESS=True, PLATFORM_ADMIN_FULL_ACCESS_GROUPS=["demo"], DEBUG=False)
    def test_warns_when_on_outside_development(self):
        from apps.core.full_access import check_full_access

        found = check_full_access()
        self.assertEqual([m.id for m in found], ["core.W001"])
        self.assertEqual(found[0].level, checks.WARNING)

    @override_settings(PLATFORM_ADMIN_FULL_ACCESS=False, DEBUG=False)
    def test_quiet_when_off(self):
        from apps.core.full_access import check_full_access

        self.assertEqual(check_full_access(), [])
