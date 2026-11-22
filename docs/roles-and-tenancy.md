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
| Platform admin (developer) | System | Configure and maintain. No routine access to salary or sensitive student data |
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
- Platform admin access to sensitive data is a logged "break-glass" action.
- Approvals: salary runs, fee concessions, refunds, large expenses, scholarship repayments.

## Access management
- Roles and their permissions are built in and defined in one file (`apps/core/roles.py`). Custom roles may come later.
- The Access management page (`/access/`) lists who has which role at which scope. The platform admin assigns and removes roles there; the chairman can view it for their own group.
- Removing access ends the membership (it is kept, with who ended it and when). Every grant and removal is written to the audit log.
- Platform admin assignments are made with a management command, not from the page.
