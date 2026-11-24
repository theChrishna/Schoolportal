"""
Colours, focus and fresh static files (docs/design-reference.md, layout step 2).

The colour settings in static/css/site.css are checked for contrast here, so a later change cannot quietly make
text or field edges too faint for older staff.
"""

import os
import re
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from apps.core.assets import file_version
from apps.core.tests.helpers import World

CSS = (Path(settings.BASE_DIR) / "static" / "css" / "site.css").read_text()


def root_tokens():
    block = CSS[CSS.index(":root {"):]
    block = block[:block.index("}")]
    return dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-fA-F]{6})", block))


def without_root_and_print(css):
    root = css.index(":root {")
    css = css[:root] + css[css.index("}", root) + 1:]
    out, i = [], 0
    while (j := css.find("@media print", i)) >= 0:
        out.append(css[i:j])
        k, depth = css.index("{", j) + 1, 1
        while depth:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        i = k
    return "".join(out) + css[i:]


def contrast(a, b):
    def lum(h):
        r, g, b_ = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
        f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b_)
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


class ColourTests(SimpleTestCase):
    def test_no_colour_is_typed_outside_the_colour_settings(self):
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,6}\b", without_root_and_print(CSS)), [])

    def test_text_and_edges_are_strong_enough(self):
        t = root_tokens()
        text_pairs = [  # (foreground, background): 4.5:1 or more
            ("text", "bg"), ("text", "surface"), ("text", "surface-muted"), ("muted", "bg"), ("muted", "surface"),
            ("muted", "surface-muted"), ("placeholder", "surface"), ("accent", "surface"), ("accent", "bg"),
            ("accent", "accent-tint"), ("on-accent", "accent"), ("on-accent", "accent-hover"),
            ("on-accent", "danger-text"), ("ok-text", "ok-bg"), ("warn-text", "warn-bg"), ("danger-text", "danger-bg"),
            ("info-text", "info-bg"), ("warn-text", "surface"), ("danger-text", "surface"),
        ]
        for fg, bg in text_pairs:
            self.assertGreaterEqual(contrast(t[fg], t[bg]), 4.5, f"--{fg} on --{bg}")
        edge_pairs = [  # field edges and the focus ring: 3:1 or more
            ("field-border", "surface"), ("field-border", "bg"), ("accent", "surface"), ("accent", "bg"),
            ("ok-edge", "surface"), ("warn-edge", "surface"), ("danger-edge", "surface"), ("info-edge", "surface"),
        ]
        for fg, bg in edge_pairs:
            self.assertGreaterEqual(contrast(t[fg], t[bg]), 3.0, f"--{fg} against --{bg}")

    def test_the_accent_is_not_the_info_blue(self):
        t = root_tokens()
        self.assertNotEqual(t["accent"], t["info-text"])
        self.assertEqual(t["accent"], "#0b6b6f")  # Peacock teal, decided 24-11-2026

    def test_every_control_gets_the_focus_ring(self):
        self.assertIn(":focus-visible { outline: var(--focus-width) solid var(--focus); outline-offset: 2px; }", CSS)
        self.assertNotRegex(without_root_and_print(CSS), r"outline:\s*(none|0)\s*;(?![^\n]*skip link)")


class FreshStaticTests(SimpleTestCase):
    def test_the_version_follows_the_file_content(self):
        with tempfile.NamedTemporaryFile("w", suffix=".css", delete=False) as f:
            f.write("a { color: red; }")
        try:
            first = file_version(f.name)
            with open(f.name, "w") as again:
                again.write("a { color: blue; }")
            os.utime(f.name, ns=(1, os.stat(f.name).st_mtime_ns + 1_000_000))
            self.assertRegex(first, r"^[0-9a-f]{10}$")
            self.assertNotEqual(file_version(f.name), first)
        finally:
            os.unlink(f.name)
        self.assertEqual(file_version("/no/such/file.css"), "")


class PageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()

    def test_styles_and_scripts_have_fresh_addresses(self):
        self.client.force_login(self.w.head_a)
        page = self.client.get(reverse("home")).content.decode()
        for name in ("css/site.css", "js/inputs.js", "js/live.js"):
            self.assertRegex(page, rf'"{settings.STATIC_URL}{name}\?v=[0-9a-f]{{10}}"')

    def test_skip_link_is_the_first_link_and_leads_to_the_page(self):
        for user in (None, self.w.head_a):
            if user:
                self.client.force_login(user)
            page = self.client.get(reverse("home") if user else reverse("accounts:login")).content.decode()
            body = page[page.index("<body>"):]
            first_link = re.search(r"<a\b[^>]*>", body).group(0)
            self.assertIn('class="skip-link"', first_link)
            self.assertIn('href="#content"', first_link)
            self.assertIn('Skip to the page', body)
            self.assertIn('<main class="content page-width" id="content" tabindex="-1">', page)
