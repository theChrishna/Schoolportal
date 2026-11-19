# Build steps

Do one step at a time. Ask Claude Code for a plan first, approve it, then build. Commit after each working step.

- [x] 1. Project setup: Django project, PostgreSQL, Docker, settings from environment, login page
- [x] 2. Core: Group, Institute, custom User, Membership, roles, tenant-scoped base model, audit log
- [ ] 3. Tests for tenant separation and role permissions
- [ ] 4. Students and guardians
- [ ] 5. Documents tab: types, checklist, upload, verify, private download, access log
- [ ] 6. Scholarships: schemes, applications, payouts, statuses, Scholarship list page, Excel upload
- [ ] 7. Exams and exam attendance, absent list, repayment due and repaid records
- [ ] 8. Fees: structure, ledger, receipts, payment gateway
- [ ] 9. Staff, attendance, leave
- [ ] 10. Payroll
- [ ] 11. Dashboards and reports (chairman's combined view)
- [ ] 12. DPDP: notices, consent, retention, breach process

## Prompt for step 1 (paste into Claude Code)
Read CLAUDE.md and docs/. Plan step 1 only: Django 5 project with PostgreSQL, Docker Compose, settings read from environment variables, and a working login page. Show me the plan and file list first. Do not start until I approve.

## Prompt for step 2
Read CLAUDE.md and docs/roles-and-tenancy.md. Plan step 2: Group, Institute, custom User model, Membership with roles and scope, an abstract tenant-scoped model that filters queries by the user's memberships, and an audit log. Show the plan and the tables first. Do not start until I approve.
