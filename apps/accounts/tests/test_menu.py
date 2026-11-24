"""The narrow menu (a person's choice): saved per person, off by default, words kept for screen readers."""

import re
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from apps.core.tests.helpers import World

CSS = (Path(settings.BASE_DIR) / "static" / "css" / "site.css").read_text()
JS = (Path(settings.BASE_DIR) / "static" / "js" / "menu.js").read_text()


class MenuChoiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()

    def choose(self, narrow, next_url="/students/"):
        return self.client.post(reverse("accounts:menu"), {"narrow": narrow, "next": next_url})

    def test_off_by_default_and_saved_per_person(self):
        self.assertFalse(self.w.head_a.narrow_menu)
        self.client.force_login(self.w.head_a)
        self.assertRedirects(self.choose("1"), "/students/", fetch_redirect_response=False)
        self.w.head_a.refresh_from_db()
        self.assertTrue(self.w.head_a.narrow_menu)
        self.w.hr_a.refresh_from_db()
        self.assertFalse(self.w.hr_a.narrow_menu)  # someone else's choice is untouched
        self.choose("0")
        self.w.head_a.refresh_from_db()
        self.assertFalse(self.w.head_a.narrow_menu)

    def test_only_signed_in_people_by_post_to_a_safe_address(self):
        self.assertEqual(self.client.get(reverse("accounts:menu")).status_code, 405)
        response = self.choose("1")
        self.assertIn(reverse("accounts:login"), response["Location"])
        self.client.force_login(self.w.head_a)
        self.assertEqual(self.choose("1", next_url="https://example.com/")["Location"], "/")
        self.choose("x")  # anything else changes nothing
        self.w.head_a.refresh_from_db()
        self.assertTrue(self.w.head_a.narrow_menu)

    def test_the_page_shows_the_strip_only_for_people_who_chose_it(self):
        self.client.force_login(self.w.head_a)
        page = self.client.get(reverse("students:list")).content.decode()
        self.assertIn('<div class="frame has-sidebar">', page)
        self.assertNotIn("rail-toggle", page)
        self.assertIn("Make the menu narrow", page)
        self.choose("1")
        page = self.client.get(reverse("students:list")).content.decode()
        self.assertIn('<div class="frame has-sidebar menu-narrow">', page)
        self.assertRegex(page, r'<button type="button" class="nav-link rail-toggle" aria-expanded="false" '
                               r'aria-controls="sidebar" hidden>')
        self.assertIn("Make the menu wide", page)
        sidebar = page[page.index('id="sidebar"'):page.index("<main")]
        for word in ("Home", "Students", "Fees due", "Setup"):  # every item keeps its words for screen readers
            self.assertIn(f"<span>{word}</span>", sidebar)


class MenuStyleTests(TestCase):
    def test_the_strip_is_for_wide_screens_with_scripts_only(self):
        block = CSS[CSS.index("@media (min-width: 1101px) {"):]
        block = block[:block.index("\n}\n")]
        rules = [line for line in block.splitlines() if "menu-narrow" in line and "{" in line]
        self.assertTrue(rules)
        for rule in rules:
            self.assertTrue(rule.strip().startswith(".js "), rule)  # without scripts: the full menu
        self.assertNotRegex(CSS[:CSS.index("@media (min-width: 1101px) {")], r"\.menu-narrow \.sidebar \{")

    def test_words_are_hidden_from_sight_only_never_removed(self):
        self.assertIn(":is(.nav-link > span, .brand, .user-email) {\n    position: absolute; width: 1px; height: 1px;"
                      " overflow: hidden; clip: rect(0 0 0 0);", CSS)
        self.assertNotRegex(CSS, r"menu-narrow[^{]*nav-link > span[^{]*\{[^}]*display:\s*none")

    def test_reduced_motion_opens_at_once_and_the_delays_are_short(self):
        self.assertRegex(CSS, r"@media \(prefers-reduced-motion: reduce\) \{\s*\.menu-narrow \.sidebar, "
                              r"\.menu-narrow \.sidebar \* \{ transition: none !important; \}")
        self.assertIn("setTimeout(function () { setOpen(true); }, 150)", JS)
        self.assertIn("if (!keyboardInside()) { setOpen(false); } }, 300)", JS)
        self.assertIn('event.key !== "Escape"', JS)
        self.assertTrue(re.search(r'toggle\.setAttribute\("aria-expanded"', JS))
