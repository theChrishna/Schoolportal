# First run: starting a new organisation from nothing

How a brand new portal is set up, and **blank mode**, a separate empty database for testing exactly that with
fake data. The demo database (with its fake demo groups) is never touched.

**Blank mode is for development only. It must never be enabled in production** (`docs/LOCK-LATER.md`). It refuses
to start when `DJANGO_DEBUG` is off.

## Blank mode in short
- One line in `.env` chooses the database: `PORTAL_MODE=demo` (the usual one, the default) or `PORTAL_MODE=blank`.
- Blank mode uses its own database (`<demo database name>_blank`, e.g. `institute_blank`) and its own document
  bucket (`<bucket>-blank`). Nothing from the demo database is shown or changed.
- Each database carries a mark (`core.DatabaseMark`): "demo" or "blank". The portal refuses to start when the mark
  does not match the mode (`core.E002`), and the seed commands (`seed_dev_data` and the other `seed_dev_*`)
  refuse to run in blank mode, so demo data can never end up in the blank database.
- In blank mode only, the platform admin's full access mode covers **every demo group in the blank database**, and
  the group made on the welcome page is marked as a demo group by itself. No group name is needed in `.env`. In
  demo mode nothing changes: full access still needs the group's short name in `PLATFORM_ADMIN_FULL_ACCESS_GROUPS`.
- Setup and the welcome page show "This is a test copy (blank mode)". Use only fake names and numbers.

## Commands
Run these from your computer (not inside Docker), with `docker compose up -d` running.

1. Make the blank database (once): `scripts/blank-db.sh create`
   It creates the database, migrates it, marks it as blank and makes its document bucket.
2. Switch the portal to it: set `PORTAL_MODE=blank` in `.env`, then `docker compose up -d`.
3. Create the one platform admin: `docker compose exec web python manage.py create_platform_admin <email> --name "Fake Admin"`
   It asks for the password twice and creates nothing else: no group, no institute, no data.
4. Open http://localhost:8000 and sign in as that platform admin.
5. Back to the demo data: set `PORTAL_MODE=demo` in `.env`, then `docker compose up -d`.

Other commands:
- Which mode is on, and what each database is marked as: `scripts/blank-db.sh status`
- Start again from nothing: `scripts/blank-db.sh reset`. It asks you to type `reset blank`, saves a backup into
  `backups/` (kept out of Git), then empties the blank database and prepares it again. Then repeat step 3. It works
  only on a database whose name ends in `_blank` and that is marked blank.
- Show or set a database's mark by hand: `docker compose exec web python manage.py mark_database --show`
  (`mark_database demo|blank`; marking a database blank needs blank mode and an empty database).

**Careful:** `docker compose down -v` deletes the database volume, which holds **both** the demo and the blank
database. Use `scripts/blank-db.sh reset` to empty only the blank one.

## The path through the screens
1. **Sign in as the platform admin.** With no group yet, every page leads to **"Let's set up your organisation"**.
2. **Welcome page:** the organisation (name; the short name is made from it if left empty) and its first institute
   (name and short code, e.g. SDC). Both are made in one step and logged (`group_created`, `institute_created`).
   - In blank mode (with full access on), the platform admin goes straight to the institute's **setup checklist**.
   - Otherwise the platform admin cannot set the institute up, and goes to **Add a person** to add the chairman
     and the head, who do it.
3. **Add a person** (Access page, platform admin only for now): name, email, role and place in one form. The portal
   makes a temporary password, shows it **once** (never stored or logged), and the person must choose their own
   password at the first sign-in. Logged as `person_added` and `access_granted`.
4. **The setup checklist** (Setup → Setup checklist, and a box on the home page until it is done) shows, for the
   active institute, each step with done / not yet and a button for those who may do it:
   academic year, classes and sections, fee structure, details printed on receipts, bank accounts, documents we
   collect, departments and designations, working days, holidays, kinds of leave, leave year, people with access,
   and (only for an institute that already has students) moving in the existing students. It is worked out from the
   data each time, so it never disagrees with the setup pages. The chairman, the head and the platform admin in
   full access mode see it; office staff are told on their home page that the institute is still being set up.
5. **Empty lists** on every module say in one sentence why they are empty and offer the one next step, only to
   people who may take it (`docs/ui-guidelines.md`, "Empty lists").

## Where it lives
- `config/portal_mode.py`: reading `PORTAL_MODE` and choosing the database and bucket.
- `apps/core/blank_mode.py`: the database mark, its startup check and the refusal of seed commands.
- `scripts/blank-db.sh`: create, reset and status.
- `apps/core/management/commands/create_platform_admin.py`, `mark_database.py`.
- `apps/core/onboarding.py` (organisation, institutes, checklist) and `apps/core/onboarding_views.py` (welcome page,
  checklist, Add a person).
- Tests: `apps/core/tests/test_blank_mode.py`, `test_create_platform_admin.py`, `test_first_run.py`, and
  `test_empty_portal.py`, which opens **every page** as every role at each empty stage (no group, no institute,
  an institute with nothing, a year only, classes only, both) and checks the empty lists.

## Later
- A second and later institute: "Add an institute" (`docs/TODO.md`). `onboarding.create_institute()` is already
  separate from the first run for this.
- The chairman adding heads and office staff logins, and email invitations instead of temporary passwords
  (`docs/TODO.md`).
