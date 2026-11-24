"""
The page title area (layout step 5): one shared piece, {% page_title %} (apps/core/templatetags/page.py).

Modules move over one at a time. MOVED lists what has moved: there, a page's <h1> must come from the shared piece,
except the "panel" pages (sign-in, error pages, "Is this right?" confirmations), which stay one card with the
heading inside.
"""

import re
from pathlib import Path

from django.conf import settings
from django.template import Context, Template, TemplateSyntaxError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from apps.core.tests.helpers import World
from apps.core.tests.test_full_access import screens_without_arguments

TEMPLATES = Path(settings.BASE_DIR) / "templates"

# What has moved to {% page_title %} (folders or single files under templates/). Grows module by module.
MOVED = ["form_page.html", "home.html", "accounts", "students", "fees", "finance", "staff", "scholarships", "exams", "academics", "core", "documents", "dashboards"]

# Focused panel pages: one card with the heading inside, no title area.
PANELS = {
    "403.html", "404.html", "500.html", "registration/login.html", "confirm.html", "scholarships/confirm.html",
    "students/admission_check.html",
    "fees/add_missed_check.html", "fees/agree_check.html", "fees/cancel_check.html", "fees/charge_check.html",
    "fees/late_fines_check.html",
    "fees/statement.html",  # a printed document with its own letterhead
    "finance/collect_check.html", "finance/deposit_check.html",
    "finance/receipt.html", "finance/refund_note.html", "finance/cash_close.html",  # printed documents
    "staff/attendance_check.html", "staff/leave_opening_check.html",
    "exams/attendance_check.html", "exams/more_absent_check.html",
    "exams/blank_sheet.html",  # a printed sheet
    "academics/convert_check.html", "academics/promote_check.html", "core/access_remove.html",
}


def moved_templates():
    for entry in MOVED:
        path = TEMPLATES / entry
        files = [path] if path.is_file() else sorted(path.rglob("*.html"))
        for f in files:
            name = str(f.relative_to(TEMPLATES))
            if name not in PANELS and not f.name.startswith("_"):
                yield name, f.read_text()


class PageTitleTagTests(SimpleTestCase):
    def render(self, text, **context):
        return Template("{% load page %}" + text).render(Context(context))

    def test_title_back_link_lead_and_actions(self):
        html = self.render('{% page_title "Students" back="/x/" back_label="All students" heading_id="list-heading" %}'
                           '{% lead %}One <strong>line</strong>.{% actions %}<a class="button" href="/new/">Add</a>'
                           '{% endpage_title %}')
        self.assertIn('<h1 id="list-heading">Students</h1>', html)
        self.assertRegex(html, r'<p class="back-link no-print"><a href="/x/"><svg[^>]*aria-hidden="true"[^>]*>.*?</svg> '
                               r'All students</a></p>')
        self.assertIn('<p class="page-lead">One <strong>line</strong>.</p>', html)
        self.assertIn('<div class="page-actions no-print"><a class="button" href="/new/">Add</a></div>', html)

    def test_only_the_title_is_needed(self):
        html = self.render("{% page_title title %}{% endpage_title %}", title="Fees due")
        self.assertIn("<h1>Fees due</h1>", html)
        for absent in ("back-link", "page-lead", "page-actions"):
            self.assertNotIn(absent, html)
        self.assertIn("</svg> Back</a>", self.render('{% page_title "X" back="/y/" %}{% endpage_title %}'))

    def test_concat_joins_an_address_and_a_number(self):
        self.assertEqual(self.render('{% concat "/fees/setup/" "?year=" 7 as u %}{{ u }}'), "/fees/setup/?year=7")

    def test_mistakes_are_errors(self):
        for text in ('{% page_title "X" colour="red" %}{% endpage_title %}',
                     '{% page_title "X" %}stray words{% endpage_title %}',
                     '{% page_title "X" %}{% lead %}a{% lead %}b{% endpage_title %}'):
            with self.subTest(text=text), self.assertRaises(TemplateSyntaxError):
                self.render(text)


class MovedPagesTests(SimpleTestCase):
    def test_moved_pages_take_their_heading_from_the_shared_piece(self):
        for name, text in moved_templates():
            if "<h1" in text or "page_title" in text:
                with self.subTest(template=name):
                    self.assertNotIn("<h1", text, "Use {% page_title %} for the page heading.")
                    self.assertIn("{% page_title", text)


class OneHeadingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()

    def test_every_page_has_exactly_one_top_heading(self):
        self.client.force_login(self.w.chairman)
        self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
        checked = 0
        for name in screens_without_arguments():
            response = self.client.get(reverse(name))
            if response.status_code != 200:
                continue
            checked += 1
            with self.subTest(page=name):
                self.assertEqual(len(re.findall(r"<h1\b", response.content.decode())), 1)
        self.assertGreater(checked, 40)
