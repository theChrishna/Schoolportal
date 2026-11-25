# Institute Management Platform

A platform to manage students, fees, scholarships, staff attendance and payroll for a group of independent institutes (India). Used internally first, and may be sold to other groups later.

Read the notes in `docs/` before working on any module. Work from `docs/TODO.md`, one step at a time.

**No real student, fee or salary data may be entered until every item in `docs/LOCK-LATER.md` is done, especially PostgreSQL row-level security.**

## Project phase: building
- We are in the building phase. The design is still changing, so keep things simple and easy to change.
- While there is no real data, migrations and the dev database can be reset (`docker compose down -v`) instead of writing complex data migrations.
- Safeguards that are deliberately postponed are listed in `docs/LOCK-LATER.md`. Add to that list when you postpone something.
- The owner will say when to lock things down. Until then, the rules below are a draft.

## Stack
- Python, Django 5, PostgreSQL
- Django REST Framework for APIs (so React can be added later)
- Server-rendered pages (Django templates + HTMX) for the first version
- Celery + Redis for background jobs
- S3-compatible private storage for documents
- Docker for local setup

## Commands
Everything runs in Docker (Python 3.13, PostgreSQL 17, SeaweedFS for private S3-compatible document storage). The host Python is not used. Setup: `cp .env.example .env`, set a secret key, then run the commands below.
- Start: `docker compose up -d --build` (app at http://localhost:8000, runserver auto-reloads)
- Run tests: `docker compose exec web python manage.py test`
- Make migrations: `docker compose exec web python manage.py makemigrations`
- Migrate: `docker compose exec web python manage.py migrate`
- Shell: `docker compose exec web python manage.py shell`
- If `web` crashed on startup: fix it, then `docker compose restart web`
- Fake demo data: `docker compose exec web python manage.py seed_dev_data` (password = `DEV_SEED_PASSWORD` in `.env`; also adds 40 fake students per demo institute)
- Fake import file: `docker compose exec web python manage.py make_sample_import --rows 3000 --errors 5` (writes `sample_students.xlsx`, git-ignored)
- Create the private document bucket: `docker compose exec web python manage.py ensure_storage` (also run by `seed_dev_data`)
- Fake document zip: `docker compose exec web python manage.py make_sample_document_zip --students 20 --errors 6` (writes `sample_documents.zip`, git-ignored)
- Clear expired import previews and bulk document uploads: `docker compose exec web python manage.py clear_expired_imports` (also runs whenever those pages are opened)
- Make a user platform admin: `docker compose exec web python manage.py grant_platform_admin <email>` (`--remove` to end it)
- Translations: after changing visible text, `docker compose exec web python manage.py makemessages -l hi --ignore "apps/*/tests/*"` updates `locale/hi/LC_MESSAGES/django.po`; once Hindi text is filled in, `compilemessages` builds it (the compiled `.mo` file is not kept in Git).
- Reset the dev database: `docker compose down -v`, then `up -d`, `migrate`, `seed_dev_data` (this deletes the blank database too)
- Blank mode (development only, never in production; `docs/first-run.md`): `scripts/blank-db.sh create` once, then `PORTAL_MODE=blank` in `.env` and `docker compose up -d`; `docker compose exec web python manage.py create_platform_admin <email>` for the one sign-in. `scripts/blank-db.sh reset` (backs up into `backups/`, then empties it) and `status`. `PORTAL_MODE=demo` goes back to the demo data.
- Dependencies: edit `requirements.in`, then regenerate the hashed lock file `requirements.txt` with the pip-compile command in README.md. Never hand-edit `requirements.txt`.

## Layout
- `config/`: settings (all env-driven via django-environ), urls, wsgi/asgi
- `apps/<module>/`: one Django app per module, app label = module name (e.g. `apps.accounts` → `accounts`)
- `templates/` and `static/`: project-wide templates and CSS (fonts: self-hosted Inter 4.1 + Noto Sans Devanagari 2.007 as one family "Portal Sans", `static/fonts/README.md`, rebuilt with `scripts/build_fonts.py`; type scale and money rules in `docs/ui-guidelines.md` "Text and numbers"; `/dev/type-sample/` in development only)
- Screen text: every visible word is translatable (`{% translate %}` / `{% blocktranslate %}` in templates, `gettext` / `gettext_lazy` in Python) and uses the plain words in `docs/ui-guidelines.md`. Each user's language is saved on `User.language` (`apps/accounts/language.py`).
- Live search and live filters on every list: HTMX 2.0.11 self-hosted in `static/vendor/htmx-2.0.11/` (loaded in `templates/base.html`, with `static/js/live.js`). One shared piece: the view returns `apps.core.live.live_list(request, page, results, context, found=..., heading=...)`; the page uses `_live_form.html` + `_live_list.html` (+ `_live_pages.html`). A live request asks the same view as the full page and gets only the results part. Suggestions under a box (Collect fees, student pickers in forms) use `live.suggestions()` and `data-suggest`, and only suggest. Rules in `docs/ui-guidelines.md` ("Live search and live filters"). Never a CDN; to update HTMX, put the new version in a new folder and change the one path in `base.html`.
- Page frame (`templates/base.html`, `docs/ui-guidelines.md` "Page frame and width"): sidebar on the left (`--sidebar-width`), slim top bar, the page up to `--content-max`; below 1100px a Menu button (`static/js/menu.js`) opens the sidebar. The profile menu (top right) and the My account page (`/accounts/me/`) draw from one list, `apps/accounts/profile.py` (`ITEMS`: language, appearance, change password, narrow/wide menu, sign out; context processor `profile_items` / `profile`). Appearance = `User.theme` (light by default, dark, system; `apps/accounts/appearance.py`): `data-theme` on `<html>`, one dark colour list in `site.css` (screen only; `.paper` for the receipt and fee statement stays light), `static/js/theme.js` for "Match my computer". Each person may choose a narrow menu (`User.narrow_menu`, off by default, `apps/accounts/menu.py`): a strip of icons that opens over the page on hover, Tab or "Show the menu" (wide screens with scripts only). The sidebar is one list in `apps/core/navigation.py` (`MENU`, items with a permission each; adding an item is one `Item(...)` line); templates get `nav_items` / `nav_groups`. Every page title uses `{% load page %}{% page_title %}` (back link, the only `<h1>`, `{% lead %}`, `{% actions %}`); panels and printed documents are the exceptions (`apps/core/tests/test_page_titles.py`). Icons: `{% load icons %}{% icon "name" %}` (Lucide, self-hosted, `apps/core/icons.py`; `manage.py build_icons`), always with words. Colours: named settings in `:root` of `site.css` only, each with a dark value in the dark list (both contrast tested in `apps/core/tests/test_design_tokens.py`). Styles and scripts are linked with `{% load assets %}{% fresh_static %}` (`?v=` content hash). After adding a template tag file, restart `web`.
- Screen building blocks: dates with `apps.core.fields.DateDMYField` (DD-MM-YYYY; `static/js/inputs.js` adds the hyphens as the person types digits), mobile numbers with `apps.core.fields.PhoneInput` (10 digits, same script), money with `{% load display %}{{ amount|inr }}`, risky actions confirmed on `templates/confirm.html` (never a browser pop-up), plain default form errors (`apps/core/fields.py`). Sign-in limits: 2 h without activity, 12 h at most (`apps/accounts/session.py`, `SESSION_IDLE_SECONDS` / `SESSION_MAX_SECONDS`).
- `apps/academics`: AcademicYear (first and last day set by each institute, one current year), SchoolClass ("moves up to", last class of a course), Section, Enrolment (a student's class for a year; changes end the old row and add a new one, so the history stays).
  - A student's class always comes from the current year's Enrolment (`student.class_section`, `Student.objects.with_class(year)` / `in_classes(...)`). `Student.old_class_text` / `old_section_text` only keep what was typed before classes existed, until "Check class names" (`conversion.py`) turns them into classes.
  - "Move students to the next year" (`promotion.py`, permission `students.promote`, chairman and head) works one class at a time: choose → check → save. Completed / Left change the study status from the last day of the year.
  - Exams belong to an academic year and a set of classes (`Exam.classes`); scholarship applications to an academic year.
- `apps/fees`: FeeHead, InstalmentPlan + Instalment, FeeRate (year + class + kind of fee → amount + plan), OptionalFee (who takes transport/hostel), Charge (append-only; signed amount). Rules and all writes in `apps/fees/services.py` (whole-rupee split with the remainder on the last instalment, mid-year joiners, "Correct the fee", copy a year). Notes: `docs/fees-staff-payroll.md`.
- Fees agreed at admission (`apps/fees/agreements.py`, `admission.py`, notes in `docs/fees-staff-payroll.md`): "Add a student" charges the student at once and records the fee for the year as ONE total: "Same as the fee structure" (ticked by default) or an agreed total (`fees.agree`), split by the portal over every charged instalment (whole rupees, remainder on the last) or by kind of fee by hand. FeeAgreement (`basis`, `split`) + FeeAgreementLine (one per instalment, never changed) keep standard and agreed amounts; the ledger charges exactly the stored amounts (lower = concession of kind "agreed", higher = "Agreed extra"). Within the limits (AgreedFeeRule less / `higher_up_to`) at once, otherwise another person with `fees.approve` decides; the fee structure is owed meanwhile. "Change the agreed total" adds only the difference, on unpaid instalments. Older agreements (`split="older"`) keep the per-kind rule. After saving, collectors go to Collect fees for the first deposit (a normal receipt). Total payable / Paid so far / Balance come from `accounts.summary()` / `student_balances()`. Demo: `seed_dev_admissions`.
- `apps/finance`: MoneyAccount, LedgerEntry (append-only), Payment (status only moves forward: received / waiting to clear / cleared / bounced / cancelled), Allocation (append-only; which fee line a payment pays; refunds and "use the extra amount" add more rows), Receipt + ReceiptCounter (numbers per institute and April–March year, no gaps; refund notes have their own `R/` sequence), ReceiptPrint (recorded from the browser's before-print event), ReceiptDetails, Refund (asked → approved/refused → paid out), CashClose (handed over → counted by someone else → deposited) and Deposit (`apps/finance/cash.py`). All writes in `apps/finance/services.py`. What is still owed = charges − allocations (`apps/fees/accounts.py`). The cashier role sees only their own collections. Notes: `docs/finance.md`.
- `apps/dashboards`: read-only figures for one institute (`figures.py`), the chairman's "All institutes" view (`combined.py`: only their groups, one institute at a time in `tenant_scope`, inside a READ ONLY transaction, never `unscoped`), the "At a glance" box on the home page (`views.glance`), and the Money / Students / Scholarships pages. Never keeps its own totals: "still to pay" always comes from `apps/fees/accounts.py` (`student_balances()` / `summary()`), so dashboards, the Fees tab and the fees due list agree.
- `apps/staff`: Department, Designation, StaffMember (one per institute; no Aadhaar, bank or pay details; optional login link), StaffChange (history, only added to), Holiday, WorkingWeek (from a date; `calendar.py` says if a day is working, a holiday or a weekly day off), StaffImport, StaffAttendance + AttendanceChange (`attendance.py`: mark everyone present, then the exceptions; earlier days need a reason), LeaveType + LeaveYear + Leave + LeaveEntry (`leave.py`: balances are entries only ever added; an approved leave marks attendance; nobody approves their own leave, and an approver whose login is not linked to a staff record must confirm it is not theirs). Writes in `services.py` / `attendance.py` / `leave.py`. Notes and open questions: `docs/staff.md`.
- `apps/exams`: Exam, AttendanceSheet (private scans), AttendanceEntry, ExamAttendance, AttendanceChange. Attendance is typed as absent numbers → check → save (`apps/exams/services.py`); it sends `attendance_marked` and asks `CORRECTION_GUARDS` (`apps/exams/signals.py`).
- `apps/scholarships`: Scheme, Application, Payment, ExamCondition, Repayment, StatusEntry, ScholarshipImport. Status rules in `status.py`; changes only via `services.py` / `conditions.py`. Money is `DecimalField(12, 2)`; payment and paying-back records are never changed (reversal entries). Money confirmations use the two-step pattern (`step=check` → `scholarships/confirm.html` → `step=save`).
- Passwords: everyone has "Change my password" (`/accounts/password/`, `apps/accounts/password.py`). A password set by someone else (admin "Add user" or password form, `changepassword`, `createsuperuser`) sets `User.must_change_password`, and every page then leads to "Change my password" until the person picks their own. Seed commands are excepted (they set `_skip_forced_change`).
- Setup (`/setup/`, was "Data tools" at `/data-tools/`, which forwards; `apps/core/views.py`, URL name `core:data_tools`): imports, bulk uploads, documents we collect, who can use the portal. Every setup page counts as Setup in the sidebar (`SETUP_PATHS` in `apps/core/navigation.py`). Imports and bulk uploads need `students.import` / `documents.bulk_upload` / `scholarships.import` (chairman and head only); never put them on daily screens.
- Forms where people enter many records offer "Save and add next" (a second submit button `name="then" value="next"`). Lists people need on paper get a print view (`templates/_print_button.html`, print CSS hides navigation and buttons).
- Auth: `accounts.User` (email login, no username; email is lowercased in code and unique on `Lower(email)` in the DB). Only the chairman, heads and office staff log in. Parents and students have no login.
- `apps/core`: Group, Institute, Membership (role at a scope), AuditEvent, DatabaseMark (demo / blank).
  - First run (`docs/first-run.md`): blank mode is chosen in `config/portal_mode.py` (`PORTAL_MODE`, its own database and bucket), guarded in `apps/core/blank_mode.py` (database mark, `core.E002`, seed commands refuse). "Let's set up your organisation", the setup checklist and "Add a person" (temporary password shown once, forced change) are `apps/core/onboarding.py` + `onboarding_views.py`; the checklist is worked out from the data, never stored.
  - Empty lists: `{% empty_state %}` / `{% no_match %}` (`apps/core/templatetags/page.py`) and `live_list(nothing_yet=...)`; rules in `docs/ui-guidelines.md` "Empty lists". `apps/core/tests/test_empty_portal.py` opens every page with no data as every role.
  - Roles and permissions: edit `apps/core/roles.py` only.
  - Checks: `apps/core/access.py` (`can(user, perm, institute)`); views use `InstitutePermissionRequiredMixin` with `permission_required = Perm.X`.
  - Platform admin full access mode (draft, changed by choice; `docs/roles-and-tenancy.md`): `PLATFORM_ADMIN_FULL_ACCESS` + `PLATFORM_ADMIN_FULL_ACCESS_GROUPS` (off and empty unless the environment sets them; on for `demo` in `.env.example`). The platform admin then holds the chairman role in the named groups, only if they are marked `Group.is_demo` (set by `seed_dev_data`, and by the welcome page in blank mode only). In blank mode it covers every demo group in the blank database, with no group named. Audit entries get `full_access=True`; a banner shows on every page; Setup and `manage.py check` warn (`apps/core/full_access.py`). The old rule "no routine access to salary or sensitive student data" is a draft, changed by choice.
  - Rules that need a different person (agreed fee, cash count, own leave): `apps/core/same_person.py`. Everyone is held to them; only the platform admin in full access mode may go past one with the tick box "I confirm I am doing this on purpose", logged as `same_person_rule_overridden`. New rules of this kind use the same module.
  - Every business table inherits `TenantModel` (`apps/core/tenancy.py`). `Model.objects` is filtered to the active institute and raises `NoTenantSelected` if none; `Model.unscoped` only when deliberate. Outside requests use `with tenant_scope(institute):`.
  - Audit: write only through `apps.core.audit.record(...)`.
  - Tests use a test-only `Note(TenantModel)` in `apps/core/tests/testapp` (installed only for `manage.py test`).
  - Downloads (CSV/XLSX): build them with `apps/core/exports.py` (`to_csv`, `to_xlsx`), never by hand.
- `apps/students`: Student, Guardian, StudentGuardian (link), StudentStatusChange, StudentImport.
  - Status rules: `apps/students/status.py`. Writes go through `apps/students/services.py` (audit included).
  - Import: `apps/students/importer.py` (read → check → preview → save; new students only, all or nothing).
- `apps/documents`: DocumentType (per institute, with category), StudentDocument, DocumentVersion (one per uploaded file; status per version).
  - Category limits per role: `DOCUMENT_CATEGORY_LIMITS` in `apps/core/roles.py`, applied only through `apps/documents/access.py` and `services.py`.
  - File checks: `apps/documents/validation.py`. Storage: only `apps/documents/storage.py` talks to the bucket.
  - Opening a file: `OpenView` → audit `document_opened` → redirect to a signed link (`DOCUMENT_LINK_SECONDS`). Never link to storage directly.
  - Bulk upload: `apps/documents/bulk.py` (zip of `<admission no>__<TYPE CODE>.<ext>`; check → preview → save all or nothing; zip held in private storage until confirm/cancel/24 h).
  - Tests use in-memory storage and a fake link signer (`apps/documents/tests/fakes.py`).

## Design rules (draft until locked)
1. **Tenancy.** Every business table belongs to a Group and an Institute. Every query is filtered by them. A user must never see another institute's data unless their role allows it.
2. **Money records are append-only.** Payments, payouts, repayments, receipts and salary runs are never edited or deleted. Mistakes are fixed by adding a correction or reversal entry.
3. **Audit log.** Every important action (create, status change, approval, document view) is logged with who, what and when.
4. **Config, not code.** Fee heads, tax ceilings, PF/ESI rates and salary rules live in settings tables with effective dates. Never hard-code them.
5. **Private documents.** Student files are never public. Open them only through a permission check that gives a short-lived link, and log each view.
6. **Status changes only move forward** and are logged. Corrections are new entries.
7. **A person confirms sensitive actions** (repayment due, salary run, refunds). The system suggests and flags; it does not decide alone.
8. **Safe downloads.** Every file the app writes for download (CSV, Excel) goes through `apps/core/exports.py`, which prefixes any cell starting with `=`, `+`, `-` or `@` so Excel does not run it as a formula.
9. **Easy to use.** Users are mostly older office staff who are not comfortable with software. Every screen follows `docs/ui-guidelines.md`: large text, plain words, one main action per screen, everything translatable (English first, Hindi later), printable lists, no Excel needed for daily work.
10. **Fake data only** in development. No real student or salary data, and no secrets in Git.
11. **Write tests** for permissions, tenant separation, fees, scholarships and payroll.

## Working style
- Before building a step, write a short plan and wait for approval.
- Keep each change small. Commit after each working step.
- Keep Django apps separate by module: accounts, core, students, fees, scholarships, staff, payroll.
