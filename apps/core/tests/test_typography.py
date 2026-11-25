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


def screen_css():
    """The stylesheet without its @media print blocks (paper has its own sizes)."""
    out, i = [], 0
    while (j := CSS.find("@media print", i)) >= 0:
        out.append(CSS[i:j])
        k, depth = CSS.index("{", j) + 1, 1
        while depth:
            depth += {"{": 1, "}": -1}.get(CSS[k], 0)
            k += 1
        i = k
    return "".join(out) + CSS[i:]


def token(name, css=CSS):
    return re.search(rf"--{name}:\s*([^;]+);", css).group(1).strip()


class ScaleTests(SimpleTestCase):
    def test_nothing_on_screen_is_smaller_than_18px(self):
        for value, unit in re.findall(r"font-size:\s*([\d.]+)(rem|em|px|pt)", screen_css()):
            size = float(value) * (18 if unit in ("rem", "em") else 1)
            with self.subTest(size=f"{value}{unit}"):
                self.assertNotEqual(unit, "pt", "pt sizes are for paper only")
                self.assertGreaterEqual(size, 18)

    def test_headings_keep_the_reference_proportions_to_the_body(self):
        rem = lambda name: float(token(name).removesuffix("rem"))  # noqa: E731
        self.assertEqual(rem("text-body"), 1.0)                     # 18px (the reference's 14px)
        self.assertEqual(rem("text-title"), 2.0)                    # 36px page title
        self.assertAlmostEqual(rem("text-h2") * 18, 24, delta=0.1)  # section title
        self.assertAlmostEqual(rem("text-h3") * 18, 20, delta=0.1)  # sub-heading
        self.assertIn("h1 { font-size: var(--text-title); font-weight: var(--weight-semibold);", CSS)

    def test_hindi_pages_never_tighten_letters_and_get_taller_lines(self):
        hindi = CSS[CSS.index(":lang(hi) {"):]
        hindi = hindi[:hindi.index("}")]
        self.assertEqual(token("tracking-body", hindi), "0")
        self.assertEqual(token("tracking-title", hindi), "0")
        self.assertGreater(float(token("leading-heading", hindi)), float(token("leading-heading")))
        self.assertGreater(float(token("leading-tight", hindi)), float(token("leading-tight")))
        self.assertIn("letter-spacing: var(--tracking-body);", CSS)
        self.assertIn(':where([lang="hi"]) { letter-spacing: 0; line-height: var(--leading-body); }', CSS)


class MoneyTests(SimpleTestCase):
    def test_money_on_screen_has_indian_grouping_and_the_real_minus_sign(self):
        from decimal import Decimal

        from apps.core.templatetags.display import inr

        self.assertEqual(inr(Decimal("125000")), "₹1,25,000.00")
        self.assertEqual(inr(1234567.5), "₹12,34,567.50")
        self.assertEqual(inr(Decimal("-500")), "−₹500.00")
        self.assertEqual(inr(0), "₹0.00")

    def test_exports_keep_plain_numbers_with_the_ordinary_minus(self):
        import io
        from decimal import Decimal

        from openpyxl import load_workbook

        from apps.core.exports import to_csv, to_xlsx

        rows = [["A-1", Decimal("-500.00"), Decimal("125000.00")]]
        csv_text = to_csv(["Admission number", "Paid", "Owed"], rows)
        csv_text = csv_text.decode() if isinstance(csv_text, bytes) else csv_text
        self.assertIn("-500.00", csv_text)
        self.assertNotIn("−", csv_text)
        self.assertNotIn("₹", csv_text)
        sheet = load_workbook(io.BytesIO(to_xlsx(["Admission number", "Paid", "Owed"], rows))).active
        self.assertEqual(float(sheet["B2"].value), -500.0)  # a number another program can add up
        self.assertEqual(float(sheet["C2"].value), 125000.0)

    def test_money_columns_are_right_aligned_with_their_headers(self):
        self.assertIn(".table td.money, .table th.money { text-align: right; }", CSS)
        self.assertRegex(CSS, r"\.table th, \.table td, [^{]*\{ font-variant-numeric: tabular-nums; \}")
        templates = Path(settings.BASE_DIR) / "templates"
        for path in templates.rglob("*.html"):
            text = path.read_text()
            for table in re.findall(r"<table\b.*?</table>", text, re.S):
                rows = re.findall(r"<tr\b.*?</tr>", table, re.S)
                head = next((r for r in rows if "<th" in r and "<td" not in r), None)  # a real header row
                if head and re.search(r'<td[^>]*class="[^"]*\bmoney\b', table):
                    with self.subTest(template=str(path.relative_to(templates))):
                        self.assertRegex(table, r'<th[^>]*class="[^"]*\bmoney\b', "Mark the money column's <th>.")


class IdNumberTests(SimpleTestCase):
    FIELD = r"(?:admission_number|staff_number|display_number|cheque_number)"

    def test_the_filter_keeps_a_number_on_one_line(self):
        from apps.core.templatetags.display import id_number

        self.assertEqual(id_number("ARTS-00007"), '<span class="id-number">ARTS-00007</span>')
        self.assertEqual(id_number("<b>"), '<span class="id-number">&lt;b&gt;</span>')  # escaped
        self.assertEqual(id_number(""), "")
        self.assertIn(".id-number { white-space: nowrap; }", CSS)

    def test_every_number_shown_as_text_uses_it(self):
        out = re.compile(r"\{\{\s*([a-z_][\w.]*\.)?" + self.FIELD + r"((?:\|[^}|]+)*)\s*\}\}")
        templates = Path(settings.BASE_DIR) / "templates"
        for path in templates.rglob("*.html"):
            text = path.read_text()
            for m in out.finditer(text):
                inside_a_tag = text.rfind("<", 0, m.start()) > text.rfind(">", 0, m.start())
                # The browser's title bar shows plain text only: no HTML there.
                in_title = text.rfind("{% block title %}", 0, m.start()) > text.rfind("{% endblock %}", 0, m.start())
                if not inside_a_tag and not in_title:  # addresses, form values and titles stay plain
                    with self.subTest(template=str(path.relative_to(templates)), use=m.group(0)):
                        self.assertIn("id_number", m.group(0))


class TitleTests(SimpleTestCase):
    def test_no_html_in_the_browser_title(self):
        templates = Path(settings.BASE_DIR) / "templates"
        for path in templates.rglob("*.html"):
            for block in re.findall(r"\{% block title %\}(.*?)\{% endblock %\}", path.read_text(), re.S):
                with self.subTest(template=str(path.relative_to(templates))):
                    self.assertNotIn("id_number", block)


class IdNumberPageTests(__import__("apps.fees.tests.test_student_fees", fromlist=["StudentFeesBase"]).StudentFeesBase):
    def test_lists_show_admission_numbers_on_one_line(self):
        from django.urls import reverse

        page = self.client.get(reverse("students:list")).content.decode()
        self.assertIn('<span class="id-number">A-1</span>', page)
