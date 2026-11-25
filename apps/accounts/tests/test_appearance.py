"""Appearance (apps/accounts/appearance.py): light by default, dark or "match my computer" by choice, paper always light."""

from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from apps.core.icons import ICONS
from apps.core.tests.helpers import World


def html_tag(page):
    text = page.content.decode()
    return text[text.index("<html"):text.index(">", text.index("<html")) + 1]


class AppearanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()

    def choose(self, user, theme):
        self.client.force_login(user)
        return self.client.post(reverse("accounts:appearance"), {"theme": theme, "next": "/students/"})

    def test_light_by_default_and_on_signed_out_pages(self):
        self.assertIn('data-theme="light"', html_tag(self.client.get(reverse("accounts:login"))))
        self.client.force_login(self.w.head_a)
        tag = html_tag(self.client.get(reverse("home")))
        self.assertIn('data-theme="light"', tag)
        self.assertNotIn("data-theme-choice", tag)
        self.assertEqual(self.w.head_a.theme, "light")

    def test_each_person_chooses_and_it_is_kept(self):
        response = self.choose(self.w.head_a, "dark")
        self.assertRedirects(response, "/students/", fetch_redirect_response=False)
        self.w.head_a.refresh_from_db()
        self.assertEqual(self.w.head_a.theme, "dark")
        page = self.client.get(reverse("home"))
        self.assertIn('data-theme="dark"', html_tag(page))
        self.assertNotIn("js/theme.js", page.content.decode())  # dark needs no script
        self.client.force_login(self.w.hr_a)
        self.assertIn('data-theme="light"', html_tag(self.client.get(reverse("home"))))  # others unaffected

    def test_match_my_computer_starts_light_and_the_script_decides(self):
        self.choose(self.w.head_a, "system")
        page = self.client.get(reverse("home"))
        tag = html_tag(page)
        self.assertIn('data-theme="light"', tag)  # without scripts: light
        self.assertIn('data-theme-choice="system"', tag)
        text = page.content.decode()
        self.assertLess(text.index("js/theme.js"), text.index("</head>"))  # before the page is drawn, not deferred
        self.assertNotRegex(text, r'theme\.js[^>]*defer')

    def test_unknown_choices_and_other_sites_are_ignored(self):
        self.choose(self.w.head_a, "purple")
        self.w.head_a.refresh_from_db()
        self.assertEqual(self.w.head_a.theme, "light")
        response = self.client.post(reverse("accounts:appearance"), {"theme": "dark", "next": "https://example.com/"})
        self.assertEqual(response["Location"], "/")
        self.assertEqual(self.client.get(reverse("accounts:appearance")).status_code, 405)

    def test_it_is_in_the_profile_menu_and_on_my_account(self):
        self.client.force_login(self.w.head_a)
        page = self.client.get(reverse("accounts:me")).content.decode()
        for words in ("Appearance", "Light", "Dark", "Match my computer", "Printing is always light."):
            self.assertIn(words, page)
        self.assertIn('value="light" class="profile-lang is-current" aria-current="true"', page)
        self.assertNotIn('lang=""', page)
        self.assertIn("sun-moon", ICONS)

    def test_paper_stays_light(self):
        css = (Path(settings.BASE_DIR) / "static" / "css" / "site.css").read_text()
        self.assertIn(":root, .paper {", css)
        templates = Path(settings.BASE_DIR) / "templates"
        self.assertIn('<article class="receipt paper">', (templates / "finance" / "receipt.html").read_text())
        self.assertIn('<div class="paper statement-paper">', (templates / "fees" / "statement.html").read_text())
