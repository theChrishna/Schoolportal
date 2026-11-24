"""The page frame (layout step 4): sidebar, slim top bar, Menu button below 1100px, print without the frame."""

import re
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from apps.core.tests.helpers import World

CSS = (Path(settings.BASE_DIR) / "static" / "css" / "site.css").read_text()


def print_css():
    return "".join(re.findall(r"@media print \{(.*?)\n\}", CSS, re.S))


class FrameTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()

    def page(self, user, name="home", institute=None):
        self.client.force_login(user)
        if institute:
            self.client.post(reverse("core:select_institute"), {"institute": institute.pk})
        return self.client.get(reverse(name)).content.decode()

    def test_signed_in_pages_have_the_sidebar_menu_with_words_and_icons(self):
        page = self.page(self.w.head_a, "students:list")
        self.assertIn('<div class="sidebar" id="sidebar">', page)
        self.assertIn('<nav aria-label="Main menu">', page)
        sidebar = page[page.index('id="sidebar"'):page.index('<main')]
        links = re.findall(r'<a class="nav-link[^"]*"[^>]*>(.*?)</a>', sidebar, re.S)
        self.assertGreater(len(links), 5)
        for link in links:  # every item: an icon hidden from screen readers, and its words
            self.assertIn('aria-hidden="true"', link)
            self.assertRegex(link, r"<span>\w")
        self.assertIn('class="nav-link is-current" href="/students/" aria-current="page"', sidebar)
        self.assertNotIn("Signed in as", sidebar)  # moved to the profile menu (apps/accounts/profile.py)
        self.assertNotIn("Change my password", sidebar)

    def test_the_top_bar_keeps_where_you_work_and_the_menu_button(self):
        page = self.page(self.w.chairman, institute=self.w.a)
        topbar = page[page.index('<header class="topbar">'):page.index("</header>")]
        self.assertIn("You are working in:", topbar)
        self.assertIn("Change institute", topbar)
        self.assertIn("Sign out", topbar)
        self.assertRegex(topbar, r'<button type="button" class="menu-button button-small" aria-expanded="false" '
                                 r'aria-controls="sidebar" hidden>')
        self.assertRegex(page, rf'<script src="{settings.STATIC_URL}js/menu.js\?v=[0-9a-f]{{10}}"></script>')

    def test_a_section_shows_its_pages_while_you_are_in_it(self):
        page = self.page(self.w.chairman, "dashboards:combined", institute=self.w.a)
        sub = page[page.index('<ul class="nav-sub">'):]
        sub = sub[:sub.index("</ul>")]
        self.assertIn("Dashboard", sub)
        self.assertIn(f'href="{reverse("dashboards:combined")}" aria-current="page"', sub)
        students = self.page(self.w.chairman, "students:list")
        self.assertNotIn('<ul class="nav-sub">', students)  # closed elsewhere

    def test_signed_out_pages_have_no_sidebar(self):
        self.client.logout()
        page = self.client.get(reverse("accounts:login")).content.decode()
        self.assertNotIn('id="sidebar"', page)
        self.assertNotIn("menu-button", page)
        self.assertIn('<div class="frame">', page)

    def test_the_old_80_percent_width_is_gone_and_the_page_has_a_maximum(self):
        self.assertNotIn("page-width", CSS)
        self.assertIn("--content-max: 100rem;", CSS)
        self.assertIn("--sidebar-width: 16.5rem;", CSS)
        self.assertNotIn("page-width", self.page(self.w.head_a))

    def test_paper_shows_the_page_without_the_frame(self):
        printed = print_css()
        for part in (".topbar", ".sidebar", ".skip-link", ".full-access-banner"):
            self.assertIn(part, printed)
        self.assertIn(".frame { display: block;", printed)

    def test_setup_has_a_new_address_and_the_old_one_forwards(self):
        self.assertEqual(reverse("core:data_tools"), "/setup/")
        self.client.force_login(self.w.head_a)
        old = self.client.get("/data-tools/?x=1")
        self.assertEqual((old.status_code, old["Location"]), (301, "/setup/?x=1"))
        self.assertContains(self.client.get("/setup/"), "<h1>Setup</h1>")
