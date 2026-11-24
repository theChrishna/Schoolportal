# Lucide icons 1.70.0 (self-hosted)

- Source: the official npm package `lucide-static` 1.70.0 (published 06-11-2026), https://registry.npmjs.org/lucide-static/-/lucide-static-1.70.0.tgz
- Checked on 24-11-2026 against the registry's published checksum:
  `sha512-A9UgY98g94IuHQY7rl7/AFwHX7T1qNpzryim+Kw5CGhdV2STobtBY+ib/Z44ohyqXEJB88gvXFAeJ87uOOHKLw==`
- Licence: ISC, plus MIT for the icons Lucide took from the Feather project. Both notices are in `LICENSE` (copied unchanged from the package).
- Only the icons the portal uses are kept, in `icons/`. The list is `ICONS` in `apps/core/icons.py`.
- `sprite.svg` is built from `icons/` by `docker compose exec web python manage.py build_icons`. Do not edit it by hand.

To add an icon: download the same package version, check the checksum as above, copy the one SVG into `icons/`, add its name to `ICONS`, run `build_icons`.
To update Lucide: a new folder `lucide-<new version>/`, then change `LUCIDE_VERSION` in `apps/core/icons.py`.
