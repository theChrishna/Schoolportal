"""
Build the portal's two web fonts (static/fonts/README.md). Run once per font update, outside the app:

    python3 -m venv /tmp/fontvenv && /tmp/fontvenv/bin/pip install "fonttools==4.68.0" "brotli==1.2.1"
    /tmp/fontvenv/bin/python -I scripts/build_fonts.py <InterVariable.ttf> <NotoSansDevanagari[wght].ttf> static/fonts

Inputs (checked as written in static/fonts/README.md):
  - Inter 4.1, docs/font-files/InterVariable.ttf from the v4.1 tag of github.com/rsms/inter
  - Noto Sans Devanagari 2.007, unhinted/slim-variable-ttf/NotoSansDevanagari[wght].ttf from the release zip
Output: one variable WOFF2 per font, weights 400 to 700 only, only the characters listed below.
"""

import io
import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

# Inter: English text, accented names, punctuation, ₹, arrows, the real minus sign.
INTER_UNICODES = (
    list(range(0x0020, 0x007F)) + list(range(0x00A0, 0x0100)) + list(range(0x0100, 0x0180))
    + list(range(0x2010, 0x2028)) + list(range(0x2030, 0x203B)) + [0x20B9, 0x2122, 0x2190, 0x2191, 0x2192, 0x2193, 0x2212]
)
# Inter features: kerning and shaping, equal-width digits, open 4/6/9 and l with a tail (cv02-cv05), capitals spacing.
INTER_FEATURES = ["kern", "calt", "ccmp", "locl", "mark", "mkmk", "tnum", "pnum", "case", "cv02", "cv03", "cv04", "cv05"]

# Noto Sans Devanagari: the Devanagari block, joiners, the dotted circle; all shaping features (Hindi needs them).
NOTO_UNICODES = list(range(0x0900, 0x0980)) + [0x200C, 0x200D, 0x25CC, 0x0020, 0x00A0]


def build(src, dest, unicodes, features, axes):
    font = instancer.instantiateVariableFont(TTFont(src), axes)
    buffer = io.BytesIO()  # save and read back, so the subsetter works on a clean font
    font.save(buffer)
    buffer.seek(0)
    font = TTFont(buffer)
    options = subset.Options()
    options.flavor = "woff2"
    options.layout_features = features
    options.name_IDs = ["*"]          # keep names (and the licence fields) as they are
    options.name_legacy = True
    options.notdef_outline = True
    options.glyph_names = False
    options.hinting = False
    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=unicodes)
    subsetter.subset(font)
    font.flavor = "woff2"
    font.save(dest)
    return Path(dest).stat().st_size


if __name__ == "__main__":
    inter_src, noto_src, out = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    (out / "inter-4.1").mkdir(parents=True, exist_ok=True)
    (out / "noto-sans-devanagari-2.007").mkdir(parents=True, exist_ok=True)
    a = build(inter_src, out / "inter-4.1" / "Inter-latin.var.woff2", INTER_UNICODES, INTER_FEATURES,
              {"wght": (400, 700), "opsz": (14, 32)})
    b = build(noto_src, out / "noto-sans-devanagari-2.007" / "NotoSansDevanagari.var.woff2", NOTO_UNICODES, ["*"],
              {"wght": (400, 700)})
    print(f"Inter-latin.var.woff2: {a / 1024:.1f} KB")
    print(f"NotoSansDevanagari.var.woff2: {b / 1024:.1f} KB")
