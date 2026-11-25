"""The profile menu, top right (apps/accounts/profile.py): items, role line, the button, and My account."""

from pathlib import Path

from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts import profile
from apps.core.icons import ICONS
from apps.core.roles import Role
from apps.core.tests.helpers import World, grant, make_user
from apps.core.tests.test_full_access import FULL, mark_demo

CSS = (Path(settings.BASE_DIR) / "static" / "css" / "site.css").read_text()
JS = (Path(settings.BASE_DIR) / "static" / "js" / "menu.js").read_text()


def panel(html):
    """The profile panel's markup, from the page."""
    start = html.index('<div class="profile-panel"')
    return html[start:html.index("</header>", start)]


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.two_roles = make_user("two.roles@example.test")
        grant(cls.two_roles, Role.CASHIER, institute=cls.w.a)
        grant(cls.two_roles, Role.REGISTRAR, institute=cls.w.a)

    def get(self, user, name="home", institute=None):
        self.client.force_login(user)
        if institute is not None:
            self.client.post(reverse("core:select_institute"), {"institute": institute.pk})
        return self.client.get(reverse(name))

    def keys(self, user, institute=None):
        return [i["key"] for i in self.get(user, institute=institute).context["profile_items"]]


class ItemTests(Base):
    def test_each_item_appears_for_the_right_person(self):
        self.assertEqual(self.keys(self.w.head_a), ["language", "appearance", "password", "menu_narrow", "sign_out"])
        self.client.post(reverse("accounts:menu"), {"narrow": "1", "next": "/"})
        self.assertEqual(self.keys(self.w.head_a), ["language", "appearance", "password", "menu_wide", "sign_out"])
        self.assertEqual(self.keys(self.w.hr_a), ["language", "appearance", "password", "menu_narrow", "sign_out"])  # unaffected

    def test_the_language_item_needs_more_than_one_language(self):
        with override_settings(LANGUAGES=[("en", "English")]):
            self.assertNotIn("language", self.keys(self.w.head_a))

    def test_the_language_item_offers_each_language_in_its_own_words_and_marks_the_current(self):
        item = next(i for i in self.get(self.w.head_a).context["profile_items"] if i["key"] == "language")
        self.assertEqual([c["label"] for c in item["choices"]], ["English", "हिंदी"])
        self.assertEqual([c["current"] for c in item["choices"]], [True, False])

    def test_signed_out_pages_have_no_profile_menu_but_keep_the_language_link(self):
        self.client.logout()
        page = self.client.get(reverse("accounts:login"))
        self.assertEqual(list(page.context["profile_items"]), [])
        html = page.content.decode()
        self.assertNotIn("profile-button", html)
        self.assertIn('class="language-switch"', html)

    def test_the_menu_and_the_page_use_one_list(self):
        for item in profile.ITEMS:
            self.assertTrue(item.label and item.hint)
            self.assertIn(item.icon, ICONS)
            self.assertIn(item.kind, ("link", "post", "choice"))
        html = self.get(self.w.head_a).content.decode()
        page = self.client.get(reverse("accounts:me")).content.decode()
        for key in ("language", "appearance", "password", "menu_narrow", "sign_out"):
            self.assertIn(f'data-item="{key}"', panel(html))
            self.assertIn(f'data-item="{key}"', page)


class SummaryTests(Base):
    def line(self, user, institute=None, name="home"):
        return self.get(user, name, institute).context["profile"]["role_line"]

    def test_role_and_institute(self):
        self.assertEqual(self.line(self.w.head_a), "Head of institute, Institute A")
        self.assertEqual(self.line(self.w.chairman, institute=self.w.a), "Chairman, Demo Group")
        self.assertEqual(self.line(self.two_roles), "Cashier, Registrar, Institute A")

    def test_a_person_at_two_institutes_sees_only_the_one_they_work_in(self):
        self.assertEqual(self.line(self.w.accountant_both, institute=self.w.a), "Accountant, Institute A")
        html = self.client.get(reverse("home")).content.decode()
        self.assertNotIn("Institute B", panel(html))
        self.assertEqual(self.line(self.w.accountant_both, institute=self.w.b), "Accountant, Institute B")
        self.assertNotIn("Institute A", panel(self.client.get(reverse("home")).content.decode()))

    def test_nothing_from_another_group_appears(self):
        html = panel(self.get(self.w.head_a).content.decode())
        for other in ("Institute X", "Other Group", "head.x@example.test"):
            self.assertNotIn(other, html)

    def test_the_platform_admin_with_full_access_off_and_on(self):
        self.assertEqual(self.line(self.w.platform), "System administrator")
        mark_demo(self.w.group)
        with FULL:
            self.assertEqual(self.line(self.w.platform, institute=self.w.a),
                             "System administrator in full access mode, Institute A")

    def test_the_name_falls_back_to_the_first_name_then_the_email(self):
        user = self.w.head_a
        self.assertEqual(self.get(user).context["profile"]["name"], "head.a@example.test")  # no name yet
        user.first_name = "Asha"
        user.save()
        self.assertEqual(self.get(user).context["profile"]["name"], "Asha")
        user.last_name = "Kumari"
        user.save()
        self.assertEqual(self.get(user).context["profile"]["name"], "Asha Kumari")


class ButtonAndPanelTests(Base):
    def test_the_button_has_a_label_aria_expanded_and_a_link_for_no_scripts(self):
        html = self.get(self.w.head_a).content.decode()
        self.assertRegex(html, r'<button type="button" class="profile-button button-small" aria-expanded="false" '
                               r'aria-controls="profile-panel" title="My account" hidden>'
                               r'<span class="visually-hidden">My account: head.a@example.test</span><svg')
        self.assertIn(f'<a class="profile-link button-small" href="{reverse("accounts:me")}" title="My account">', html)
        self.assertIn('<div class="profile-panel" id="profile-panel" hidden>', html)

    def test_the_panel_shows_name_email_role_and_the_items(self):
        html = panel(self.get(self.w.head_a).content.decode())
        for text in ("head.a@example.test", "Head of institute, Institute A", "Language", "English", "हिंदी",
                     "Change my password", "Make the menu narrow", "Sign out"):
            self.assertIn(text, html)
        self.assertIn(f'action="{reverse("accounts:logout")}"', html)

    def test_the_moved_items_are_gone_from_the_old_places(self):
        html = self.get(self.w.head_a).content.decode()
        sidebar = html[html.index('id="sidebar"'):html.index("<main")]
        for text in ("Signed in as", "Change my password", "Make the menu", "Sign out"):
            self.assertNotIn(text, sidebar)
        outside = html.replace(panel(html), "")
        self.assertNotIn('action="/accounts/logout/"', outside)
        self.assertNotIn('class="language-switch"', outside)

    def test_the_script_and_styles(self):
        self.assertIn('button.setAttribute("aria-expanded", open ? "true" : "false");', JS)
        self.assertIn('event.key === "Escape" && isOpen()', JS)
        self.assertIn('"menus:open"', JS)
        self.assertIn(".profile-action {\n  display: flex; align-items: center; gap: 0.75rem; width: 100%; "
                      "min-height: var(--target);", CSS)  # 44px rows
        self.assertIn("@media (max-width: 700px) {\n  .profile { position: static; }", CSS)
        self.assertIn(".js .profile-link { display: none; }", CSS)  # a link only without scripts
        hidden_on_paper = CSS.index(".topbar, .sidebar, .skip-link")  # the profile menu is inside the top bar
        self.assertGreater(CSS.rfind("@media print {", 0, hidden_on_paper), CSS.rfind("\n}\n", 0, hidden_on_paper))


class AccountActionsStillWorkTests(Base):
    def test_sign_out_ends_the_session(self):
        self.client.force_login(self.w.head_a)
        self.assertEqual(self.client.post(reverse("accounts:logout")).status_code, 302)
        self.assertIn(reverse("accounts:login"), self.client.get(reverse("home"))["Location"])

    def test_the_menus_language_and_password_items_lead_to_working_pages(self):
        self.client.force_login(self.w.head_a)
        self.assertEqual(self.client.get(reverse("accounts:change_password")).status_code, 200)
        self.client.post(reverse("accounts:language"), {"language": "hi", "next": "/"})
        self.w.head_a.refresh_from_db()
        self.assertEqual(self.w.head_a.language, "hi")


class MyAccountPageTests(Base):
    def test_it_needs_a_sign_in(self):
        self.assertIn(reverse("accounts:login"), self.client.get(reverse("accounts:me"))["Location"])

    def test_it_lists_everything_without_scripts(self):
        self.client.force_login(self.w.head_a)
        html = self.client.get(reverse("accounts:me")).content.decode()
        self.assertEqual(html.count("<h1"), 1)
        for text in ("head.a@example.test", "Head of institute, Institute A", "Language", "English", "हिंदी",
                     "Change my password", "Choose a password that only you know.", "Make the menu narrow",
                     "Leave the portal on this computer.", "Sign out"):
            self.assertIn(text, html)
        self.assertIn(f'action="{reverse("accounts:logout")}"', html)  # signing out needs no script

    def test_it_stays_reachable_while_a_new_password_is_required(self):
        self.w.head_a.must_change_password = True
        self.w.head_a.save(update_fields=["must_change_password"])
        self.client.force_login(self.w.head_a)
        self.assertEqual(self.client.get(reverse("accounts:me")).status_code, 200)
        self.assertEqual(self.client.get(reverse("students:list")).status_code, 302)  # other pages still lead to the password page
