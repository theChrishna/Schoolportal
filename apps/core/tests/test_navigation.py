"""The main menu (apps/core/navigation.py): who sees which items, and which item is "you are here"."""

import dataclasses

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.core.icons import ICONS
from apps.core.navigation import MENU, Item, build, perm
from apps.core.roles import Perm, Role
from apps.core.tests.helpers import World, grant, make_user

FULL = override_settings(PLATFORM_ADMIN_FULL_ACCESS=True, PLATFORM_ADMIN_FULL_ACCESS_GROUPS=["demo"])

EVERYTHING = ["home", "collect", "collections", "new_admission", "students", "fees_due", "documents", "scholarships",
              "exams", "staff", "attendance", "attendance_month", "leave", "money", "dashboard", "today", "cheques",
              "refunds", "count_cash", "all_institutes", "setup"]


def keys(items):
    out = []
    for item in items:
        out.append(item["key"])
        out += [c["key"] for c in item["children"]]
    return out


class MenuTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.cashier = make_user("cashier.a@example.test")
        grant(cls.cashier, Role.CASHIER, institute=cls.w.a)
        cls.registrar = make_user("registrar.a@example.test")
        grant(cls.registrar, Role.REGISTRAR, institute=cls.w.a)
        cls.nobody = make_user("nobody@example.test")

    def menu_for(self, user, path=None, institute=None):
        self.client.force_login(user)
        if institute is not None:
            self.client.post(reverse("core:select_institute"), {"institute": institute.pk})
        response = self.client.get(path or reverse("home"), follow=True)
        return list(response.context["nav_items"])


class WhoSeesWhatTests(MenuTestBase):
    def test_each_role_sees_only_what_it_can_use_in_the_order_of_daily_use(self):
        expected = {
            "chairman": (self.w.chairman, EVERYTHING),
            "head": (self.w.head_a, [k for k in EVERYTHING if k != "all_institutes"]),
            "accountant": (self.w.accountant_both, ["home", "collect", "collections", "students", "fees_due",
                                                    "documents", "scholarships", "money", "dashboard", "today",
                                                    "cheques", "refunds", "count_cash"]),
            "cashier": (self.cashier, ["home", "collect", "collections", "hand_over", "students"]),
            "hr": (self.w.hr_a, ["home", "staff", "attendance", "attendance_month", "leave", "setup"]),
            "registrar": (self.registrar, ["home", "new_admission", "students", "documents", "exams", "money",
                                           "dashboard"]),
        }
        for role, (user, want) in expected.items():
            with self.subTest(role=role):
                self.assertEqual(keys(self.menu_for(user, institute=self.w.a)), want)

    def test_a_person_without_a_role_sees_only_home(self):
        self.assertEqual(keys(self.menu_for(self.nobody)), ["home"])

    def test_platform_admin_sees_setup_only_unless_full_access_is_on(self):
        self.assertEqual(keys(self.menu_for(self.w.platform)), ["home", "setup"])
        self.w.group.is_demo = True
        self.w.group.save(update_fields=["is_demo"])
        with FULL:
            self.assertEqual(keys(self.menu_for(self.w.platform, institute=self.w.a)), EVERYTHING)

    def test_signed_out_pages_have_no_menu(self):
        response = self.client.get(reverse("accounts:login"))
        self.assertEqual(list(response.context["nav_items"]), [])


class YouAreHereTests(MenuTestBase):
    def current(self, path, user=None):
        items = self.menu_for(user or self.w.chairman, path=path, institute=self.w.a)
        flat = items + [c for i in items for c in i["children"]]
        return [i["key"] for i in flat if i["current"]], [i["key"] for i in items if i["open"]]

    def test_the_longest_matching_address_wins(self):
        self.assertEqual(self.current(reverse("home")), (["home"], ["home"]))
        self.assertEqual(self.current(reverse("students:create")), (["new_admission"], ["new_admission"]))
        self.assertEqual(self.current(reverse("students:list")), (["students"], ["students"]))
        self.assertEqual(self.current(reverse("dashboards:combined")), (["all_institutes"], ["money"]))
        self.assertEqual(self.current(reverse("dashboards:money")), (["dashboard"], ["money"]))
        self.assertEqual(self.current(reverse("finance:collect_search")), (["collect"], ["collect"]))
        self.assertEqual(self.current(reverse("finance:collections")), (["collections"], ["collect"]))
        self.assertEqual(self.current(reverse("staff:leave_list")), (["leave"], ["staff"]))
        self.assertEqual(self.current(reverse("finance:refunds")), (["refunds"], ["money"]))
        self.assertEqual(self.current(reverse("finance:cash_closes")), (["count_cash"], ["money"]))

    def test_setup_pages_count_as_setup_wherever_they_live(self):
        for name in ("core:data_tools", "core:access_list", "academics:years", "fees:setup", "finance:accounts",
                     "students:import", "documents:types", "staff:holidays", "staff:leave_kinds", "staff:leave_year"):
            with self.subTest(page=name):
                self.assertEqual(self.current(reverse(name)), (["setup"], ["setup"]))

    def test_the_page_marks_the_current_item_for_screen_readers(self):
        self.client.force_login(self.w.head_a)
        page = self.client.get(reverse("students:list")).content.decode()
        self.assertIn(f'<a class="nav-link is-current" href="{reverse("students:list")}" aria-current="page">', page)
        self.assertEqual(page.count('aria-current="page"'), 1)


class MenuListTests(MenuTestBase):
    def test_every_item_leads_somewhere_and_has_a_known_icon(self):
        for item in MENU:
            for entry in (item, *item.children):
                if entry.url_name:
                    reverse(entry.url_name)
                self.assertIn(entry.icon, ICONS, entry.key)

    def test_adding_an_item_under_setup_is_one_line(self):
        # What "Add existing student" will look like: one Item in Setup's children.
        new = Item("add_existing", "Add existing student", "students:import", "user-round-plus",
                   perm(Perm.STUDENTS_IMPORT))
        menu = tuple(dataclasses.replace(i, children=(*i.children, new)) if i.key == "setup" else i for i in MENU)
        self.client.force_login(self.w.head_a)
        request = self.client.get(reverse("home")).wsgi_request
        self.assertIn("add_existing", keys(build(request, menu)))
        self.client.force_login(self.w.hr_a)
        hr_request = self.client.get(reverse("home")).wsgi_request
        self.assertNotIn("add_existing", keys(build(hr_request, menu)))  # HR cannot import students
