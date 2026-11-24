"""
Typography (docs/ui-guidelines.md "Text and numbers"): self-hosted free fonts with their licences, the size scale,
the Hindi rules, and how money is shown.
"""

import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

STATIC = Path(settings.BASE_DIR) / "static"
CSS = (STATIC / "css" / "site.css").read_text()
BASE = (Path(settings.BASE_DIR) / "templates" / "base.html").read_text()


def font_faces():
    return re.findall(r"@font-face\s*\{(.*?)\}", CSS, re.S)


class FontFileTests(SimpleTestCase):
    def test_every_web_font_is_a_local_woff2_with_its_licence(self):
        sources = []
        for block in font_faces():
            for url in re.findall(r'url\("([^"]+)"\)', block):
                sources.append(url)
                self.assertFalse(url.startswith(("http", "//")), "Fonts are self-hosted, never from a CDN.")
                self.assertTrue(url.endswith(".woff2"), url)
                path = (STATIC / "css" / url).resolve()
                self.assertTrue(path.exists(), url)
                self.assertEqual(path.read_bytes()[:4], b"wOF2", f"{url} is not a WOFF2 file")
                licence = [f for f in path.parent.iterdir() if f.name in ("LICENSE.txt", "OFL.txt")]
                self.assertTrue(licence, f"No licence file next to {url}")
                self.assertIn("SIL Open Font License", licence[0].read_text())
                self.assertRegex(path.parent.name, r"-\d+\.\d+", "Each font version has its own folder")
                self.assertIn("font-display: swap", block)
                self.assertIn("unicode-range", block)
        self.assertEqual(len(sources), 2)
        self.assertNotIn("fonts.googleapis", CSS + BASE)

    def test_the_fonts_stay_small(self):
        budgets = {"inter-4.1/Inter-latin.var.woff2": 60, "noto-sans-devanagari-2.007/NotoSansDevanagari.var.woff2": 90}
        for name, kb in budgets.items():
            self.assertLessEqual((STATIC / "fonts" / name).stat().st_size, kb * 1024, name)
        self.assertEqual(sorted(p.suffix for p in (STATIC / "fonts").rglob("*.woff2")), [".woff2", ".woff2"])

    def test_hindi_is_scaled_to_sit_with_inter_and_inter_is_preloaded(self):
        noto = next(b for b in font_faces() if "Devanagari" in b)
        self.assertIn("size-adjust: 102%;", noto)
        self.assertIn('<link rel="preload" href="{% static \'fonts/inter-4.1/Inter-latin.var.woff2\' %}" as="font" '
                      'type="font/woff2" crossorigin>', BASE)
        self.assertIn('--font-sans: "Portal Sans", "Portal Sans fallback"', CSS)
