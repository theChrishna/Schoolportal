# Fonts (self-hosted, never from a CDN)

The portal uses one font family in CSS, `"Portal Sans"`, made of two free fonts. Both are under the **SIL Open Font License 1.1** (`LICENSE.txt` / `OFL.txt` in each folder, copied unchanged): free to use in a product, to self-host and to cut down to the characters we need. Neither has a reserved font name.

| File | Font | Source (checked) | Weights | Characters | Size |
|---|---|---|---|---|---|
| `inter-4.1/Inter-latin.var.woff2` | **Inter 4.1** (the font of the design reference, Cloudflare's Kumo documentation) | `docs/font-files/InterVariable.ttf` at tag `v4.1` of github.com/rsms/inter (released 16-11-2024). Git blob `4ab79e0102bbe0ffa1ed879b13e52ac8c6487833`, matching the tag's tree. | 400–700 (one variable file; optical size 14–32 kept for headings) | Basic Latin, Latin-1, Latin Extended-A (accented names), dashes and quotes, ₹ (U+20B9), ™, arrows (U+2190–2193), the real minus sign (U+2212) | 47.5 KB |
| `noto-sans-devanagari-2.007/NotoSansDevanagari.var.woff2` | **Noto Sans Devanagari 2.007** (Hindi) | `NotoSansDevanagari/unhinted/slim-variable-ttf/NotoSansDevanagari[wght].ttf` from the release zip `NotoSansDevanagari-v2.007.zip` of github.com/notofonts/devanagari (released 09-09-2026), SHA-256 `820c7da45b1e63562cb41c0a8cac5d9a4202312043a3a040ed1325857ef469b1` (as published with the release). | 400–700 (one variable file) | The Devanagari block U+0900–097F, the joiners U+200C–200D, the dotted circle U+25CC; all Hindi shaping rules kept | 69.1 KB |

## How they are paired (`static/css/site.css`, top)
- Inter draws English, numbers and ₹; Noto draws Hindi (`unicode-range`), so a mixed line uses each for its own letters.
- Noto is scaled to **102%** (`size-adjust`): Inter's lowercase is 1.9% taller than Noto's own Latin, so Hindi keeps exactly the size relation Noto's designers gave it next to Latin.
- Hindi pages use letter-spacing 0 (tightened spacing breaks the line joining Hindi letters) and taller lines for headings and the menu (the marks above and below letters need room).
- `font-display: swap`: text shows at once in the stand-in font and never disappears while a font loads. The stand-in ("Portal Sans fallback", Arial resized to Inter's proportions) keeps the page from jumping when Inter arrives.
- Inter is preloaded on every page (`templates/base.html`); the Hindi file loads only when Hindi text is on the page.

## Rebuilding (only when updating a font)
1. Download the sources above and check them (`git hash-object InterVariable.ttf` must give the blob above; `shasum -a 256` of the Noto zip must match).
2. In a throwaway environment, outside the app:
   ```
   python3 -m venv /tmp/fontvenv
   /tmp/fontvenv/bin/pip install "fonttools==4.68.0" "brotli==1.2.1"
   /tmp/fontvenv/bin/python -I scripts/build_fonts.py <InterVariable.ttf> "<NotoSansDevanagari[wght].ttf>" static/fonts
   ```
   `scripts/build_fonts.py` lists the characters and features kept.
3. A new font version goes in a **new folder** (for example `inter-4.2/`), with its licence file, and the `@font-face` paths in `site.css` change; browsers then fetch it at once.
4. `apps/core/tests/test_typography.py` checks the files, licences, sizes and rules.
