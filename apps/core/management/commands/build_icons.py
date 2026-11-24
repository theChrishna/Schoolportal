import re
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.icons import ICONS, LUCIDE_VERSION, VENDOR_DIR

TAG_ATTRS = re.compile(r"<svg\b[^>]*>", re.S)


def build_sprite(folder):
    """One <symbol> per icon in ICONS, read from folder/icons/<name>.svg. Returns the sprite as text."""
    symbols = []
    for name in sorted(ICONS):
        path = folder / "icons" / f"{name}.svg"
        if not path.exists():
            raise CommandError(f"Missing icon file: {path}. Copy it from lucide-static {LUCIDE_VERSION}.")
        text = path.read_text()
        start = TAG_ATTRS.search(text)
        end = text.rfind("</svg>")
        if start is None or end == -1:
            raise CommandError(f"Not an SVG file: {path}")
        body = "\n".join(line.strip() for line in text[start.end():end].strip().splitlines())
        symbols.append(f'<symbol id="{name}" viewBox="0 0 24 24">{body}</symbol>')
    return (
        f"<!-- Lucide {LUCIDE_VERSION} (ISC; Feather-derived icons MIT): see LICENSE. "
        "Built by manage.py build_icons from icons/; do not edit by hand. -->\n"
        '<svg xmlns="http://www.w3.org/2000/svg">\n' + "\n".join(symbols) + "\n</svg>\n"
    )


class Command(BaseCommand):
    help = "Build the icon sprite (static/vendor/lucide-<version>/sprite.svg) from the icons listed in apps/core/icons.py."

    def handle(self, **options):
        folder = Path(settings.BASE_DIR) / "static" / VENDOR_DIR
        sprite = folder / "sprite.svg"
        sprite.write_text(build_sprite(folder))
        self.stdout.write(self.style.SUCCESS(f"Wrote {sprite.relative_to(settings.BASE_DIR)} with {len(ICONS)} icons."))
