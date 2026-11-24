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

## Daily attendance and the monthly sheet (12b, built)
- `StaffAttendance` (one mark per staff member per day: present, absent, half day, late, on leave; with a note, the source and room for in/out times from an attendance machine later) and `AttendanceChange` (only added to). Rules in `apps/staff/attendance.py`.
- **Staff attendance** page (HR, head, chairman: `staff.attendance`), one day at a time:
  - Only staff on the roll that day (joined on or before it, not left before it).
  - Everyone starts as **Not marked**. **Mark everyone present** (with a check page) marks only those not marked yet; staff already marked, including "On leave", are not changed.
  - Then only the exceptions: a drop-down per person (present, absent, half day, late) and a note, **Save the changes**, a check page listing only the changed lines, then save.
  - "On leave" is never set by hand: it comes from an approved leave (12c).
  - Today can be changed freely. An earlier day of this month or last month needs a reason when a mark changes, and every such change is kept (who, when, from, to, why) and shown on the staff page. Older days and future days cannot be changed.
  - On a holiday or weekly day off the page says no attendance is needed, with "Mark staff on duty anyway".
- **Monthly attendance sheet** (`staff.view`), printable on A4 landscape: one line per staff member, one column per day, with P (present), A (absent), ½ (half day), LT (late, counts as present), L (on leave), H (holiday), – (weekly day off), ? (not marked), and empty (not working here that day, or still to come). Totals per person: present (half day counts ½), absent, half days, late, leave, not marked. Filter by department. A legend in words.
- The staff page has an **Attendance** tab (one month, with the changes to earlier days).
- Home page: HR sees working staff, today's attendance not marked yet, present today, absent or on leave today, and staff who joined or left this month. The head sees "Staff present today: n of m".

## Leave (12c, built)
- `apps/staff`: LeaveType (kind of leave and its rules), LeaveYear (one is current), Leave (one leave of one person), LeaveEntry (the balance: entries only ever added; balance = their sum). Rules and every write in `apps/staff/leave.py`; pages in `views_leave.py`.
- **Kinds of leave** (Data tools, head and chairman: `staff.setup`): "Add the usual kinds of leave" copies the defaults below (with a check page); each can be changed. A kind has either **days a year** (a yearly balance), **most days for one leave** (maternity leave: no yearly balance), or neither (leave without pay: no limit). Also: most days carried into the next year, half days allowed, permanent staff only, paid or not, a certificate for more than n days in a row. A change to the days applies from the next leave year.
- **Leave year** (Data tools, `staff.setup`): set up once (first day, usually 01-01; no days are given), then **Start the new leave year** once a year, on or after its first day, after a page showing what will happen. Each working staff member gets the days a year of each kind they can take; staff joining later in the new year get a share; days left are carried forward only for kinds that allow it, up to their limit. It is refused while leave of the old year is still waiting for approval.
- **Opening leave balances** (Data tools, `staff.setup`): one kind at a time, type the days each working person still has (from the paper register); only the changed lines are saved, after a check page. Each change is a new entry ("Balance set to n").
- **Share for joining during the year:** added automatically when a staff member is added (or joins again) with a joining date inside the current leave year: the whole months left (the joining month counts only when they join on its 1st) as a share of the year, rounded to half days. Staff added with an older joining date get their balance through opening balances.
- **Adding leave** (HR, head, chairman: `staff.leave_enter`): staff member, kind, first and last day, whole days or half a day (first or second half), reason → a check page with the leave days and the balance before and after → saved as "Waiting for approval". Holidays and weekly days off are not counted. Refused: not enough days left (days already waiting count), overlapping another leave, outside the current leave year (a leave that runs into the next year is added as two leaves), before the 1st of last month, a kind for permanent staff only, a half day where the kind does not allow it, more than the most days for one leave. A note for a certificate (medical leave over 3 days) and for unpaid leave.
- **Approving or refusing** (head and chairman: `staff.leave_approve`) on a check page. **Nobody decides their own leave:** it is refused when the leave belongs to the approver's linked staff record, or the staff record has the approver's login email. When the approver's login is **not linked** to a staff record of this institute, the portal cannot check this, so the page warns them and they must tick "I confirm this is not my own leave"; this is kept on the leave and in the activity log. Refusing needs a reason.
- **An approved leave** takes the days from the balance and marks attendance "On leave" (a half-day leave: "Half day") for its working days, also for future days. A mark that was already there on an earlier day is changed and the change is kept (reason "Leave approved"). Marks from a leave cannot be changed by hand on the attendance page.
- **Cancelling** (`staff.leave_enter`, with a reason): a waiting leave, or an approved leave that has not started yet (the days go back to the balance and its attendance marks are removed). A leave that has started cannot be cancelled.
- **Where:** Leave list (live search: status, kind, department, name; printable), each leave's page, the staff page's **Leave** tab (balance per kind: opening, given, carried, taken, waiting, left; the year's leave; days given and balances typed), a Leave tile on the home page (with the number waiting), Data tools.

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
   | Maternity leave (MAT) | at most 182 days (26 weeks) for one leave, not a yearly balance | — | paid. **The CA or a lawyer must confirm the current Maternity Benefit rules** (and any state rules) before real use. |
   | Leave without pay (LWP) | no limit | — | unpaid |
4. Holidays and weekly days off inside a leave are **not** counted as leave days.
5. Staff who join during the year get a share of each leave, worked out from the whole months left, rounded to half days.
6. Leave is entered by HR (or the head) and approved by the head or the chairman. The head's own leave is approved by the chairman. Nobody approves their own leave.
7. A late mark counts as present, with no penalty.
8. Attendance of this month and last month can be changed, with a reason.
9. Staff numbers are typed by HR (the next number is suggested).
10. The CA should also confirm the state's Shops and Establishments rules for leave (earned leave in particular).
