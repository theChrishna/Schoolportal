# Build steps

Do one step at a time. Ask Claude Code for a plan first, approve it, then build. Commit after each working step.

- [x] 1. Project setup: Django project, PostgreSQL, Docker, settings from environment, login page
- [x] 2. Core: Group, Institute, custom User, Membership, roles, tenant-scoped base model, audit log
- [x] 3. Tests for tenant separation and role permissions (covered by step 2; the full role × permission matrix is in `docs/LOCK-LATER.md`)
- [x] 4. Students and guardians
- [x] 5. Documents tab: types, checklist, upload, verify, private download, access log
- [x] 6. Scholarships and exams: schemes, applications, payouts, statuses, Scholarship list page, Excel upload; exams and exam attendance, absent list, repayment due and repaid records

- [ ] 6b. Later: upload the absent list of an exam from Excel/CSV on the Data tools page, with a check-before-saving step (today it is typed from the paper sheet).

> **Before step 7:** Add academic year and a per-year enrolment (student, year, class) before building fees, because class changes every year and fees, scholarships and results depend on it.

- [ ] 7. Fee structure: per institute, class and year; fee heads, concessions, instalments, late fines
- [ ] 8. Finance ledger: append-only ledger, cash receipts (numbered per institute and financial year), cheque/DD entries, the Cashier role, daily cash close (see `docs/finance.md`)
- [ ] 9. Gateway payments and reconciliation: online payments via webhook, gateway settlements, bank statement upload and matching
- [ ] 10. Dashboards and reports: per-institute collection and cash dashboard, chairman's combined read-only view
- [ ] 11. Expenses: categories, bills attached, approval for large amounts
- [ ] 12. Staff, attendance, leave
- [ ] 13. Payroll, posting salaries to the ledger as expense entries
- [ ] 14. DPDP: notices, consent, retention, breach process

## Prompt for step 1 (paste into Claude Code)
Read CLAUDE.md and docs/. Plan step 1 only: Django 5 project with PostgreSQL, Docker Compose, settings read from environment variables, and a working login page. Show me the plan and file list first. Do not start until I approve.

## Prompt for step 2
Read CLAUDE.md and docs/roles-and-tenancy.md. Plan step 2: Group, Institute, custom User model, Membership with roles and scope, an abstract tenant-scoped model that filters queries by the user's memberships, and an audit log. Show the plan and the tables first. Do not start until I approve.
