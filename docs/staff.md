# Staff, attendance and leave (step 12)

Payroll (salary, PF, ESI, tax) is a later step. It will have its own tables that point at the staff record; the staff record never holds pay details.

## Staff records (12a, built)
- `apps/staff`: Department, Designation, StaffMember, StaffChange (history, only added to), Holiday, WorkingWeek, StaffImport.
- **One record per institute.** A person working at two institutes has two separate staff records.
- Details kept: staff number (typed by HR, unique in the institute), full name, gender, date of birth, phone, email, address, emergency contact, department, designation, kind of job (permanent, on probation, contract, part-time, visiting), joining date, status (working / left the institute), date left and why.
- **Not kept:** Aadhaar number, bank details, PAN (payroll will ask for PAN only when tax is built), photos.
- **Portal login (optional):** only for staff who also use the portal. The login must belong to a portal user of this institute, and one login links to at most one staff record per institute. It is used to stop people approving their own leave.
- **Who sees staff records:** HR, the head and the chairman (`staff.view`). Not the accountant, registrar or cashier.
- Changes: "Change details" (personal details), "Change job" (department, designation, kind of job: with a date, a reason and a check page), "Left the institute" and "Joined again" (with a check page). Each is kept in the history and the activity log (which fields changed, never the old or new values).
- **Add many staff from a file** (Data tools, chairman and head only): empty file to fill in (Excel or CSV), check before saving, printable problem list and an Excel list of problems, all or nothing, new staff only. Departments and designations not on the list yet are added (shown as "things to check"). Checked lines are cleared after saving, cancelling, or 24 hours.

## Calendar (12a, built)
- **Holidays** (Data tools, HR, head and chairman): a list per year with date and name, printable; "Copy last year's holidays" (then check each date: festival dates move).
- **Working days of the week** (Data tools, head and chairman): which weekdays are working days and the Saturday rule (every Saturday / 2nd and 4th off / no Saturdays). A change starts from a chosen date; earlier days keep the old rule.

## Open questions for the chairman (and the CA)
Every one of these is a setting with a default. Please confirm or change them.
1. **Working days:** Monday to Saturday, Sunday off, every Saturday a working day.
2. **Leave year:** January to December.
3. **Kinds of leave and days per year:**
   | Kind | Days a year | Carry forward | Notes |
   |---|---|---|---|
   | Casual leave (CL) | 12 | none | half days allowed |
   | Earned leave (EL) | 15 | yes, at most 45 saved up | permanent staff only |
   | Medical leave (ML) | 10 | yes, at most 30 saved up | a certificate for more than 3 days in a row |
   | Maternity leave (MAT) | 182 days (26 weeks) | — | paid. **The CA or a lawyer must confirm the current Maternity Benefit rules** (and any state rules) before real use. |
   | Leave without pay (LWP) | no limit | — | unpaid |
4. Holidays and weekly days off inside a leave are **not** counted as leave days.
5. Staff who join during the year get a share of each leave, worked out from the whole months left, rounded to half days.
6. Leave is entered by HR (or the head) and approved by the head or the chairman. The head's own leave is approved by the chairman. Nobody approves their own leave.
7. A late mark counts as present, with no penalty.
8. Attendance of this month and last month can be changed, with a reason.
9. Staff numbers are typed by HR (the next number is suggested).
10. The CA should also confirm the state's Shops and Establishments rules for leave (earned leave in particular).
