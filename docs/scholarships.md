# Scholarships

Scope for the first version: **record statuses only**. The system does not collect, hold or send money. It records that money was paid out and later repaid.

## Facts from the chairman
- Scholarship money comes from the government and is **paid out** (not a fee discount).
- The student must appear for the **main university exams**.
- If the student is absent, they must return the money.
- For now there are **no excuses**. Keep an "excused" option in the data, switched off.
- A student who leaves the institute still owes the money.
- The chairman or head updates the list of applicants and recipients in the portal.

## Open question to confirm
Does the money go through the institute, or straight to the student's bank account? Also check the scheme's own rules (sanction letter) for the repayment rule and who receives the repaid money.

**To confirm with the chairman:** does an absence on *any* day or paper of the main university exam count as "Absent from exam"? The portal assumes **yes** for now: a later attendance sheet for the same class only adds absent students and never marks anyone as having taken the exam.

## Two status tracks
**Scholarship:** Applied → Under review → Approved (or Rejected) → Paid

**Exam condition** (starts after Paid): Exam pending → Appeared (done) or Absent → Repayment due → Repaid

## Data
- Scheme: name, funder, rules, who manages it.
- Application: student, scheme, status, date of each change.
- Payout record: amount, date, reference number (a record only).
- Exam: university exam and date.
- Exam attendance: appeared or absent for each scholarship student.
- Repayment record: amount due, partial repayments allowed, date, reference or receipt number, who entered it. Proof goes in the student's Documents tab.

## Rules
- Statuses only move forward. Every change is logged with who and when. Fix mistakes with a correction entry.
- After an exam, list absent scholarship students. A person (chairman or head) confirms "Repayment due" with one click.
- Only accounts, the head or the chairman can mark "Repaid", and it needs a reference number or proof document.
- The guardian signs an undertaking when the scholarship is given. Store it in the Documents tab. Have a lawyer or CA check the wording.
- Visible only to chairman, head and accounts. Not to teachers or other parents.

## Screen: Scholarship list
Filters: Applied, Approved, Paid, Exam pending, Absent, Repayment due. Excel export. Upload a list by Excel/CSV with a preview and error check before saving.

## How it is built (step 6)
- **Records only.** Each payment record has "how the money went": not known (default), straight to the student's bank account, or through the institute. Nothing goes to the finance ledger yet.
- **Words on screen:** Applied → Being checked → Approved / Not approved → Money paid (only by recording a payment), or Cancelled. Exam: Exam not yet taken → Took the exam / Absent from exam → Must pay back → Paid back. "Excused" exists per scheme and is switched off.
- Rules live in `apps/scholarships/status.py` and `conditions.py`. Corrections go back one step with a reason; payment and paying-back records are corrected by reversal entries, which move the status back.
- **Which exams:** a paid scholarship is followed up for exams of its academic year and class that start **on or after the payment date** ("Exams to follow up"). The head can add an older exam by hand, with a reason.
- **Attendance** comes from the paper sheet: staff type only the admission numbers marked absent, check the names and the "N absent" line, then confirm; everyone else in those classes is marked as having taken the exam. A scan or photo of the sheet is kept privately on the exam page. One mark can be corrected with a reason, but not once the scholarship is past "Absent from exam".
- **Absent list → Must pay back:** the chairman or head confirms each student; the amount is the money paid, changeable with a reason. **Paying back** (accountant, head, chairman) needs a receipt or reference number or a proof document (kept on the Documents tab, scholarships category); paying back in parts is allowed.
- Signed undertaking: linked per scholarship; a missing one shows a warning; each scheme has a switch to block approval.
- Print views: Scholarship list, absent list, "Must pay back" list, blank attendance sheet. Excel download of the list is an extra.
- The scholarship list upload is on the Data tools page (`scholarships.import`, chairman and head).
- **Student who left before the exam** (no attendance mark): after the exam has started, the chairman or head can "Mark as absent from exam" with a reason and a confirmation page (history and activity log entries). Sheets never overwrite such a mark; "Correct a mistake" undoes it. "Must pay back" can then be confirmed as usual.
- **Another sheet for the same class** (e.g. another day or paper): "Add absent students from another sheet" — type its absent numbers, check the names (each shows its current mark and "Absent from exam"), then save. Only those students change; a student at "Took the exam" moves to "Absent from exam" with the sheet name as the reason in both the attendance and the scholarship history.
