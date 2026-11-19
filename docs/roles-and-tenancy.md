# Roles and tenancy

## Structure
Group (the organisation) → Institute (each is an independent legal entity).
- The Group is the top-level tenant. Another group that buys the product later is a separate tenant with no shared data.
- Money, payroll registrations, receipts and bank accounts stay separate per Institute.
- The chairman can view all institutes in the group through read-only combined dashboards.

## Identity vs membership
- One login per person (User).
- A Membership links a User to a Group or Institute with a Role. The same person can hold different roles at different institutes (for example, a parent with children at two institutes, or a teacher at two).

## Roles
| Role | Scope | Can do |
|---|---|---|
| Chairman | Whole group | View and manage everything; approve high-value actions |
| Platform admin (developer) | System | Configure and maintain. No routine access to salary or sensitive student data |
| Institute head | One institute | Run the institute; approve fees, payroll, admissions, repayments |
| Accountant | One institute | Fees, receipts, repayments marked as repaid |
| HR | One institute | Staff records, attendance, leave, payroll |
| Registrar | One institute | Student records and documents |

The portal is used only by the chairman, institute heads and office staff. Parents and students do not log in. Teacher and Parent / student roles may be added later.

## Rules
- Permissions attach to a role at a scope (group or institute).
- The chairman's changes go through the same workflows and are audit-logged. No silent edits.
- Platform admin access to sensitive data is a logged "break-glass" action.
- Approvals: salary runs, fee concessions, refunds, large expenses, scholarship repayments.
