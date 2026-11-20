# Lock down later

We are in the building phase and the design is still changing, so some safeguards are deliberately left out for now. Do these when the owner says the design is settled.

**No real student, fee or salary data may be entered until every item below is done, especially row-level security.**

- [ ] **PostgreSQL row-level security** on every tenant table, so the database itself blocks other institutes' rows. Must be done before any real student, fee or salary data is entered.
- [ ] Separate database roles: one for migrations (owner) and one for the app, with only INSERT and SELECT on the audit log and no TRUNCATE.
- [ ] Composite foreign key `(group_id, institute_id)` → `core_institute(group_id, id)` on every tenant table and on Membership, so a row's institute always belongs to its group.
- [ ] Cross-tenant FK checks: a row in institute A can never point at a row in institute B. Also guard `bulk_create()` and `update()` on tenant querysets.
- [ ] Audit-log database trigger that blocks UPDATE and DELETE on `core_auditevent`, even from raw SQL.
- [ ] Break-glass sessions for platform-admin access to sensitive data: reason required, short expiry, read-only, every request audited, visible to the chairman.
- [ ] Hash or mask the email address stored in failed-login audit entries.
- [ ] Full role × permission test matrix, generated from `apps/core/roles.py`.
- [ ] Period closing: lock a month or financial year so its ledger entries can no longer be added to or changed (corrections go into an open period).
- [ ] Database-level block (trigger and DB permissions) on editing or deleting ledger entries, so even raw SQL cannot change them.
- [ ] Schedule `manage.py clear_expired_imports` daily (Celery beat or cron). Until then, expired import previews are cleared whenever someone opens the import page, or by running the command by hand.
- [ ] Squash or reset migrations into a clean baseline.
