# Roles and tenancy

## Structure
Group (the organisation) → Institute (each is an independent legal entity).
- The Group is the top-level tenant. Another group that buys the product later is a separate tenant with no shared data.
- Money, payroll registrations, receipts and bank accounts stay separate per Institute.
- The chairman can view all institutes in the group through the read-only "All institutes" dashboard (step 10b, `apps/dashboards/combined.py`): one institute at a time with the normal tenant filter, inside a read-only database transaction.

## Identity vs membership
- One login per staff member (User).
- A Membership links that person to a Group or Institute with a role. For example, an accountant who works for two institutes has two memberships.

## Roles
| Role | Scope | Can do |
|---|---|---|
| Chairman | Whole group | View and manage everything; approve high-value actions |
| Platform admin (developer) | System | Configure and maintain. ~~No routine access to salary or sensitive student data~~ (draft, changed by choice: see "Platform admin full access mode" below) |
| Institute head | One institute | Run the institute; approve fees, payroll, admissions, repayments |
| Accountant | One institute | Fees, receipts, repayments marked as repaid |
| HR | One institute | Staff records, attendance, leave, payroll |
| Registrar | One institute | Student records and documents |
| Cashier | One institute | Collect cash, cheques and DDs and print receipts; sees only their own collections; submits the daily cash close (step 8c). Cannot cancel receipts, record bank payments or see the fees due list |

The portal is used only by the chairman, institute heads and office staff. Parents and students do not log in. Teacher and Parent / student roles may be added later.

The Cashier role was added in step 8 (`apps/core/roles.py`).

## Rules
- Permissions attach to a role at a scope (group or institute).
- The chairman's changes go through the same workflows and are audit-logged. No silent edits.
- ~~Platform admin access to sensitive data is a logged "break-glass" action.~~ Draft, changed by choice: while building and demoing, the platform admin may have full access (below). Break-glass access is listed in `docs/LOCK-LATER.md` for before real data.
- Approvals: salary runs, fee concessions, refunds, large expenses, scholarship repayments.

## Platform admin full access mode (draft, changed by choice)
The owner decided on purpose that the platform admin needs full power while building and demoing, without signing in as different demo users. The earlier rule ("no routine access to salary or sensitive student data") was a draft and is changed for now. Before real data, decide whether to switch it off and replace it with break-glass access (`docs/LOCK-LATER.md`).

- **Settings:** `PLATFORM_ADMIN_FULL_ACCESS` (on or off) and `PLATFORM_ADMIN_FULL_ACCESS_GROUPS` (group short names, e.g. `demo`). Both are off or empty unless the environment sets them, so production has them only if its settings say so. An empty list covers nothing. The local `.env` and `.env.example` turn the mode on for the `demo` group. Tests always start with it off.
- **What it gives:** in each named group, the platform admin holds the chairman role (`apps/core/access.py`). The chairman already has every institute permission with no document category limit, so this equals the chairman plus every institute role: every screen and action, including money, salary, staff, leave, scholarships and documents. Giving and removing access stays the platform admin's own job, as before.
- **Demo groups only:** it works only in groups marked as demo (`Group.is_demo`). `seed_dev_data` sets it, and so does the welcome page ("Let's set up your organisation") in blank mode only; it is read-only in the Django admin. A named group that is not marked as demo gets no full access, and the Setup page shows a warning.
- **Blank mode** (`PORTAL_MODE=blank`, development only, `docs/first-run.md`): the mode covers every demo group in the blank database, with no group named in `PLATFORM_ADMIN_FULL_ACCESS_GROUPS`. In demo mode the named groups are still needed.
- **Other groups:** never visible. Groups not named in the setting stay closed.
- **Activity log:** everything the platform admin does in this mode is logged as usual, with `AuditEvent.full_access = True`. `full_access_started` is logged once per sign-in.
- **Banner:** "Full access mode" shows at the top of every page for the platform admin while it is on.
- **Warnings:** the Setup page (for the platform admin and the chairman) warns when the mode is on and DEBUG is off, when no group is named, or when a named group is missing or not marked as demo. `manage.py check` (and so every start) warns when it is on and DEBUG is off (`core.W001`, `apps/core/full_access.py`).
- **Off:** the platform admin goes back to the old limited behaviour at once (access is checked again on every page).

### Rules that need a different person
These rules stay in force for everyone. Only the platform admin in full access mode may go past one, by ticking "I confirm I am doing this on purpose". Each time is logged as `same_person_rule_overridden` with the rule's name (`apps/core/same_person.py`).

| Rule | Where in the code |
|---|---|
| Nobody approves or refuses a fee they agreed at admission (`fees.decide_own_agreed_fee`) | `apps/fees/agreements.py` `decision_refusal`, `approve`, `refuse`; `apps/fees/agreement_views.py` |
| Nobody counts a cash close they handed over (`finance.count_own_cash_close`) | `apps/finance/cash.py` `count_refusal`, `count`; `apps/finance/views_8c.py`; `templates/finance/cash_closes.html` |
| Nobody approves or refuses their own leave (`staff.decide_own_leave`) | `apps/staff/leave.py` `decision_refusal`, `approve`, `refuse`; `apps/staff/views_leave.py` |

Not affected: the "confirm this is not your own leave" box for an approver whose login is not linked to a staff record (still shown); the cashier seeing only their own collections (a permission, not a rule about people); the forced password change.

Not built yet (`docs/LOCK-LATER.md`): a different person to approve a refund, approve a concession, verify a document, or cancel a receipt. When built, they use `apps/core/same_person.py` too.

## Access management
- Roles and their permissions are built in and defined in one file (`apps/core/roles.py`). Custom roles may come later.
- The Access management page (`/access/`) lists who has which role at which scope. The platform admin assigns and removes roles there; the chairman can view it for their own group.
- Removing access ends the membership (it is kept, with who ended it and when). Every grant and removal is written to the audit log.
- Platform admin assignments are made with a management command, not from the page.
