"""Self-hosted Lucide icons (apps/core/icons.py): the sprite, the licence and the {% icon %} tag."""

import re
from pathlib import Path

from django.conf import settings
from django.template import Context, Template, TemplateSyntaxError
from django.test import SimpleTestCase

from apps.core.icons import ICONS, SPRITE, VENDOR_DIR
from apps.core.management.commands.build_icons import build_sprite

FOLDER = Path(settings.BASE_DIR) / "static" / VENDOR_DIR


class SpriteTests(SimpleTestCase):
    def test_the_committed_sprite_is_up_to_date_and_has_every_icon(self):
        sprite = (FOLDER / "sprite.svg").read_text()
        self.assertEqual(sprite, build_sprite(FOLDER), "Run `manage.py build_icons` after changing the icons.")
        self.assertEqual(set(re.findall(r'<symbol id="([a-z0-9-]+)"', sprite)), set(ICONS))

    def test_only_the_icons_we_use_are_kept(self):
        self.assertEqual({p.stem for p in (FOLDER / "icons").glob("*.svg")}, set(ICONS))

    def test_the_sprite_holds_drawings_only(self):
        sprite = (FOLDER / "sprite.svg").read_text().lower()
        for unsafe in ("<script", "javascript:", " on", "href=", "<foreignobject", "<image"):
            self.assertNotIn(unsafe, sprite)

    def test_both_licence_notices_are_kept(self):
        licence = (FOLDER / "LICENSE").read_text()
        self.assertIn("ISC License", licence)
        self.assertIn("The MIT License (MIT) (for the icons listed above)", licence)


class IconTagTests(SimpleTestCase):
    def render(self, text):
        return Template("{% load icons %}" + text).render(Context())

    def test_icon_is_hidden_from_screen_readers_and_uses_the_self_hosted_sprite(self):
        html = self.render('{% icon "users" %} Staff')
        self.assertIn('aria-hidden="true"', html)
        self.assertIn('focusable="false"', html)
        self.assertRegex(html, rf'href="{settings.STATIC_URL}{SPRITE}\?v=[0-9a-f]{{10}}#users"')
        self.assertTrue(html.endswith(" Staff"))
        self.assertNotIn("http", html.split("href=")[1].split("#")[0])  # never a CDN

    def test_an_unknown_icon_is_an_error(self):
        with self.assertRaises(TemplateSyntaxError):
            self.render('{% icon "not-an-icon" %}')
