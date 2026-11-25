# Build steps

Do one step at a time. Ask Claude Code for a plan first, approve it, then build. Commit after each working step.

- [x] 1. Project setup: Django project, PostgreSQL, Docker, settings from environment, login page
- [x] 2. Core: Group, Institute, custom User, Membership, roles, tenant-scoped base model, audit log
- [x] 3. Tests for tenant separation and role permissions (covered by step 2; the full role × permission matrix is in `docs/LOCK-LATER.md`)
- [x] 4. Students and guardians
- [x] 5. Documents tab: types, checklist, upload, verify, private download, access log
- [x] 6. Scholarships and exams: schemes, applications, payouts, statuses, Scholarship list page, Excel upload; exams and exam attendance, absent list, repayment due and repaid records

- [ ] 6b. Later: upload the absent list of an exam from Excel/CSV on the Setup page, with a check-before-saving step (today it is typed from the paper sheet).

- [x] 7. Academic year, classes and fee structure, in three commits:
  - [x] 7a. Academic years (dates set by each institute), classes and sections, a class per student per year (with history), "Check class names" to turn the old typed names into classes, "Move students to the next year" (chairman and head)
  - [x] 7b. Fee heads, instalment plans, fee rates per class and year, creating the fee charges
  - [x] 7c. Concessions (RTE included), late fines (confirmed by a person), the Fees tab, the fees due list and printing
- [x] 8. Finance ledger: append-only ledger, cash receipts (numbered per institute and financial year), cheque/DD entries, the Cashier role, daily cash close (see `docs/finance.md`), in three commits:
  - [x] 8a. Money accounts, ledger, payments and allocations, receipts, the cashier role, "Collect fees", still to pay with payments
  - [x] 8b. Cheques/DDs cleared or bounced, bank transfer and UPI, cancelling receipts, using extra money for other instalments, refunds
  - [x] 8c. Daily cash close, bank deposits, "Today's money"
- [ ] 9. Gateway payments and reconciliation: online payments via webhook, gateway settlements, bank statement upload and matching
- [x] 10. Dashboards and reports: per-institute collection and cash dashboard, chairman's combined read-only view (built before step 9), in two commits:
  - [x] 10a. Shared per-line calculation (Fees tab, fees due list and dashboards always agree), "At a glance" on each home page, Money / Students / Scholarships dashboards with print and period choice
  - [x] 10b. The chairman's combined read-only view of all institutes
- [ ] 11. Expenses: categories, bills attached, approval for large amounts
- [x] 12. Staff, attendance, leave (see `docs/staff.md`), in three commits:
  - [x] 12a. Staff records, departments and designations, holidays, working days, add many staff from a file
  - [x] 12b. Daily staff attendance and the monthly attendance sheet
  - [x] 12c. Leave: kinds of leave, leave year, balances (with opening balances), adding and approving leave
- [ ] Later (leave): shorten a leave that has started ("came back early"); a leave across two leave years in one go; the share of earned leave when someone becomes permanent during the year (today: opening balances); leave asked for by staff themselves (today HR enters it).
- [ ] 13. Payroll, posting salaries to the ledger as expense entries

- [ ] Later: filters for the cheques, refunds and hand-overs lists, once those lists get long. Reuse the shared live-list piece (`apps/core/live.py`, `templates/_live_*.html`; see `docs/ui-guidelines.md`).
- [ ] Screens still to build that will have a search or filters. Each reuses the shared live-list piece (`live_list()`, `_live_form.html`, `_live_list.html`) and gets a test in `apps/core/tests/test_live_lists.py` that another institute or a role without access sees nothing through the live results:
  - [x] Leave list (built in step 12c)
  - [ ] Audit log screen (today only in Django admin)
  - [ ] Receipts list (search by receipt number, student, date range)
  - [ ] Payments list (by date, how it was paid, status)
- [ ] 14. DPDP: notices, consent, retention, breach process

- [x] First run of a new organisation (`docs/first-run.md`): blank mode (a separate empty database), `create_platform_admin`, "Let's set up your organisation", the setup checklist, "Add a person", empty lists on every module, and a test that opens every page with no data.
- [ ] Next: "Add an institute": a second and later institute in the same group (Setup, platform admin), reusing `onboarding.create_institute()`; each new institute then gets its own setup checklist.
- [ ] Later: the chairman adds heads and office staff logins themselves (today only the platform admin adds people, on the Access page).
- [ ] Later: email invitations replace temporary passwords, once email sending is set up (today "Add a person" shows a temporary password once, and the person changes it at the first sign-in).

## Fees agreed at admission: questions for the chairman (draft settings in use)
Built with these draft answers. Each can be changed later without new code (roles in `apps/core/roles.py`, the limit on Setup → Rules for agreed fees).
- [ ] **Who may agree a lower fee:** draft = head, chairman and accountant (`fees.agree`). The registrar sees the standard fee only.
- [ ] **A higher total at once:** draft = ₹0 (`higher_up_to`: every total above the fee structure waits), so a typing slip is always seen. Can be raised on Setup → Rules for agreed fees.
- [ ] **The approval limit:** draft = ₹0 (every lower fee waits for approval). Above the limit a different person must approve (the head's own agreed fee goes to the chairman). The demo institute uses ₹3,000 for the demo only.
- [ ] **First year only or every year:** draft = the year of admission only (an agreed fee belongs to one academic year). Carrying it over at "Move students to the next year" can be added if wanted.
- [ ] **Admission or registration fee:** draft = set it up as an optional fee ("Only students who take it") and tick it at admission; no refunds of it are built.
- [ ] **May families choose how often to pay:** draft = no; the class's instalment plan applies (shown read-only).
- [ ] **Ask the CA:** whether charging a fee above the standard fee ("Agreed extra", always approved by the head or chairman) is allowed under the state's fee rules.
- [ ] Later: admissions for the next academic year (today only the current year; a student admitted for next year would have no class this year).
- [ ] Later: a different instalment plan for one student (today the class's plan applies; charging, "Correct the fee" and concessions all follow the class's plan).

## New layout and design language (docs/design-reference.md)
Approved on 24-11-2026. Owner's decisions:
- [x] Page width: the 80% rule is dropped. The sidebar sits on the left edge, the content fills the rest, with a maximum content width on very large screens; forms stay narrower.
- [x] Accent: option B, Peacock teal (`#0b6b6f`). Option A would look the same as the blue of info messages.
- [x] Sidebar order by daily use: Home, Collect fees, New admission, Students, Fees due, Documents, then Scholarships, Staff and leave, Money and reports, Setup. Each role sees only what it can use.
- [x] Narrow screens (below 1100 px): a "Menu" button opens the sidebar.
- [x] Icons in the sidebar (Lucide), always with the word.
- [x] The field-border fix is merged into main first (done).
- [x] The layout build (branch `new-layout`): 1 icons, 2 colours/focus/skip link/fresh static, 3 the menu list, 4 the page frame, 5 the page title area (module by module), 6 sections and Setup, 7 docs. Not merged into main yet.
- [ ] One quiet line under the title ("what this page is for") was only moved from existing text; new lines for pages without one are an owner's choice of words.
- [ ] Monthly attendance sheet at 1366px: it scrolls sideways inside its box for the last days of the month. Decide whether that page needs more room.

Recommended answers, used as drafts until the owner reviews them:
- [x] **Dark mode:** built 25-11-2026 as each person's choice (Appearance: Light by default, Dark, Match my computer); paper is always light. See `docs/design-reference.md` "Dark mode".
- [ ] **"Module" cards on setup pages** (name, one sentence, the control on the right, "How does this work?" help inside the card): yes, starting with Setup (today's Setup) and the fee and leave setup pages.
- [ ] **Messages stay** at the top of the page until the next page; no toasts that disappear on their own.
- [ ] **References:** the changelog link given first is not found; "Unified dashboard navigation" (12-10-2026), "Network Services navigation update" (15-01-2026) and the 2023 Zero Trust navigation post are used instead. Screenshots can be added to `docs/design-reference/` at any time; none are needed to start.

## GitHub
- The code is on GitHub at https://github.com/theChrishna/Schoolportal (**private**; branch `main`).
- **Push to GitHub after each finished step** (`git push`), after the tests pass.
- **Who may access the repository: only the owner (theChrishna) for now.** Do not add collaborators, make the repository public or add deploy keys without the owner's say-so.
- Before every push nothing secret may be tracked: `.env` stays out of Git (only `.env.example` with fake values is tracked), and `.gitignore` also covers keys, certificates, database dumps, backups, local data folders and uploaded documents. Real student, fee or salary data never goes to GitHub (see `docs/LOCK-LATER.md`).
- Checked on the first push: the whole history was searched for the real `.env` values, key headers and tokens; nothing was found.

## Prompt for step 1 (paste into Claude Code)
Read CLAUDE.md and docs/. Plan step 1 only: Django 5 project with PostgreSQL, Docker Compose, settings read from environment variables, and a working login page. Show me the plan and file list first. Do not start until I approve.

## Prompt for step 2
Read CLAUDE.md and docs/roles-and-tenancy.md. Plan step 2: Group, Institute, custom User model, Membership with roles and scope, an abstract tenant-scoped model that filters queries by the user's memberships, and an audit log. Show the plan and the tables first. Do not start until I approve.
