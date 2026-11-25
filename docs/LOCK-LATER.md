# Lock down later

We are in the building phase and the design is still changing, so some safeguards are deliberately left out for now. Do these when the owner says the design is settled.

**No real student, fee or salary data may be entered until every item below is done, especially row-level security.**

- [ ] **PostgreSQL row-level security** on every tenant table, so the database itself blocks other institutes' rows. Must be done before any real student, fee or salary data is entered.
- [ ] Separate database roles: one for migrations (owner) and one for the app, with only INSERT and SELECT on the audit log and no TRUNCATE.
- [ ] Composite foreign key `(group_id, institute_id)` → `core_institute(group_id, id)` on every tenant table and on Membership, so a row's institute always belongs to its group.
- [ ] Cross-tenant FK checks: a row in institute A can never point at a row in institute B. Also guard `bulk_create()` and `update()` on tenant querysets.
- [ ] Audit-log database trigger that blocks UPDATE and DELETE on `core_auditevent`, even from raw SQL.
- [ ] Break-glass sessions for platform-admin access to sensitive data: reason required, short expiry, read-only, every request audited, visible to the chairman.
- [ ] **Platform admin full access mode** (`PLATFORM_ADMIN_FULL_ACCESS`, draft, changed by choice; `docs/roles-and-tenancy.md`). Before real data, decide whether to switch it off and replace it with break-glass access (the item above). Also decide whether the tick box that lets the platform admin go past rules that need a different person (`apps/core/same_person.py`) stays.
- [ ] **Blank mode must never be enabled in production** (`PORTAL_MODE=blank`, `docs/first-run.md`). It already refuses to start without DEBUG; before go-live, also remove `PORTAL_MODE` from production settings and check that the production database carries no "blank" mark. Decide too whether the database mark (`core.DatabaseMark`, demo / blank) stays, and that a production database is never marked demo.
- [ ] **Django admin is a side door.** It skips the activity log (except core records) and the append-only rules (money records, history tables). Before real data, restrict it to the platform admin only, make it read-only for money and student records, or switch it off.
- [ ] Hash or mask the email address stored in failed-login audit entries.
- [ ] Full role × permission test matrix, generated from `apps/core/roles.py`.
- [ ] Period closing: lock a month or financial year so its ledger entries can no longer be added to or changed (corrections go into an open period).
- [ ] Database-level block (trigger and DB permissions) on editing or deleting ledger entries, fee charges (`fees_charge`), and the scholarship payment and paying-back records, so even raw SQL cannot change them.
- [ ] Schedule `manage.py clear_expired_imports` daily (Celery beat or cron). Until then, expired import previews are cleared whenever someone opens the import page, or by running the command by hand.
- [ ] **Production document storage** must be S3-compatible in an Indian region (data residency), decided before go-live.
- [ ] Finance: database block (trigger) on editing or deleting ledger entries, allocations, receipts and receipt prints, and a database check that a payment's allocations add up to its amount.
- [x] Finance: a different person must count a cash close than the one who handed it over. (Built in step 8c: nobody counts their own handover.)
- [ ] Finance: a different person must approve a refund than the one who asked; cancelling a receipt needs a second person or a time limit.
- [ ] Finance: a report of receipt number gaps and cancelled receipts for the auditor.
- [ ] Finance: a generated PDF receipt with a verification QR code.
- [ ] Finance: move the cash limit and back-dating days from settings into a settings table with effective dates (design rule 4), after the CA confirms the current law.
- [ ] Staff: the head's and the chairman's staff records must be linked to their portal logins before real use, so the portal can stop anyone approving their own leave.
- [ ] Staff (DPDP): how long records of staff who left are kept, and deleting them afterwards; staff can see their own data and ask for corrections; logging each time a staff record is opened.
- [ ] Staff: lock a month's attendance and leave once payroll has run for it.
- [ ] Staff: staff documents (certificates, ID copies) as private files with logged opening; PAN and bank details only with payroll, stored encrypted.
- [ ] Fees: require a different person to approve a concession than the one who asked for it. (Rules that need a different person go through `apps/core/same_person.py`, so the full access tick box and the log work the same way. This applies to every rule of this kind in this list.)
- [ ] Documents: require a different person to verify than the one who uploaded.
- [ ] Documents: a "withdrawn" action for the chairman and head. It stops the file from opening, deletes it from storage, and keeps a record of who withdrew it and why. For files uploaded to the wrong student, and for erasure requests.
- [ ] Documents: virus scanning (e.g. ClamAV) before a file can be opened.
- [ ] Documents: re-encode images to strip EXIF data (including GPS location) and remove active content (JavaScript, embedded files) from PDFs.
- [ ] Documents: encrypt ID-proof documents, and check that Aadhaar copies are masked.
- [ ] Document storage: bucket versioning or object lock, encryption at rest, and separate app credentials that cannot delete or list the whole bucket.
- [ ] **Password reset flow.** Today the sign-in page says "Ask your office administrator", and only the system administrator can set a new password (Django admin, or `manage.py changepassword`); the person must then choose their own at the next sign-in. Still needed: a self-service reset (a link by email or a one-time code), expiring and logged. ("Change my password" for signed-in staff is done.)
- [ ] HTMX: watch for security updates of HTMX 2.x and update `static/vendor/htmx-<version>/` (new folder, one path in `templates/base.html`). Add a Content-Security-Policy header that allows only our own scripts (HTMX runs with `allowEval: false`, so no `unsafe-eval` is needed).
- [ ] Static files with versioned names (e.g. `ManifestStaticFilesStorage`), so staff browsers load new styles after each update instead of an old cached copy. (Partly done: `{% fresh_static %}` adds `?v=<content hash>` to the stylesheet, scripts and icon sprite; hashed file names and long cache headers are still to do.)
- [ ] Squash or reset migrations into a clean baseline.
