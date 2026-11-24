# Fees, staff and payroll (later steps)

## Fees
- Fee structure per institute, class and year. Heads: tuition, transport, hostel, exam fees.
- Concessions (sibling, staff ward, RTE), late fines, instalment schedules.

### Fee structure and fee charges (step 7b, built)
Set up by the chairman or head on Data tools → Fee structure (`fees.setup`), in this order:
1. **Kinds of fee** (FeeHead), for every year: "Every student of the class" or "Only students who take it" (transport, hostel).
2. **Instalment plans** for one year: one payment, 2, 3, 4 or 12 instalments, or other. Each instalment has a name, a last day to pay and a share (%). The shares must add up to 100 %.
3. **The fee of each class** (FeeRate): for one year, class and kind of fee, the fee for the whole year and its instalment plan. Transport and hostel are one amount per class for now.
4. **Who takes** each optional fee (OptionalFee), per class.
5. **Create the fee charges**, one class at a time, with a check page. This writes Charge entries: one per student, fee and instalment.

Rules:
- Each instalment is rounded to whole rupees; whatever is left over goes on the last instalment.
- A student who joined during the year (date of admission after the first day) is charged only the instalments due on or after the date of admission. The head can add an earlier one by hand, with a reason (Fees tab, step 7c).
- A student is never charged twice for the same instalment of the same fee (database rule), so "Create the fee charges" can be run again for students added later.
- Charges are never changed or deleted. A positive amount adds to what the student owes; a negative one takes away (concession, cancellation, correction).
- Once a fee has been charged, the fee and its instalment plan are locked. "Correct the fee" changes the fee and adds a correction entry for each student charged, for the difference.
- "Copy last year's fee structure" copies the plans (dates moved on by the difference between the years' first days) and the fees into an empty year.
- No GST for now.

### Concessions, late fines, Fees tab, fees due list (step 7c, built)
- Concessions: sibling, child of a staff member, RTE (waives the whole fee), other. A share (%) or a yearly amount, for one fee or all fees. Asked by the accountant, head or chairman (`fees.concession_ask`); approved or refused (with a note) by the chairman or head (`fees.approve`). For now the person who asks may also approve (see LOCK-LATER). Approved concessions add negative entries and follow the fee when it is charged later or corrected; ending one takes them off again.
- Late fines: one rule per year (days allowed, fixed fine per late instalment, most fine per student per year). The "Late fines to confirm" page only suggests; a person ticks and confirms. No daily interest.
- Fees tab on the student profile: summary, one line per instalment, concessions, every entry; print the fee statement. Chairman/head can cancel instalments (with a reason) and add an instalment a mid-year joiner was not charged.
- When a student's status changes to "Left the institute", the chairman/head is offered to cancel the instalments due after the leaving date (check step). Amounts already due stay owed.
- Fees due list (nav "Fees"): by class/section and a "due by" date; print and Excel download.
- A scholarship never reduces the fee (shown as information only).

### Admission and the fee agreed at admission (built)
`apps/fees/agreements.py` (rules and every write), `admission.py` (a new admission in one step), `agreement_views.py`.
- **Add a student** has an **Admission** part: how the student is joining ("New admission" or "Transferred in mid-year", kept on the class record as `Enrolment.How`), class and section in the **current academic year only**, the optional fees they take (transport, hostel), and the **fee for the year**: the standard fee of each kind of fee from the fee setup, and the class's instalment plan (read-only).
- **Saving charges the student at once**, with the same rules as "Create the fee charges": never twice, and a mid-year joiner only for instalments due on or after the date of admission. "Create the fee charges" run later skips them. A standard admission saves straight away (no check page), so "Save and add the next student" stays quick.
- **Agreed fee** (permission `fees.agree`; draft: head, chairman, accountant): an agreed amount for each kind of fee, lower or higher than the standard. The difference shows while typing. A reason is needed (child of a staff member, brother or sister in the institute, agreed with the family, other, plus a few words). Scholarship is not a reason: a scholarship never reduces the fee. A short check page shows standard, agreed and difference, who decides, and what is owed and when.
  - The registrar sees only the standard fee; the accountant records an agreed fee later on the student's Fees tab ("Record an agreed fee" / "Change the agreed fee"), with the same check page.
- **Records:** `FeeAgreement` (one per student and year, with status, totals, the limit in force, who agreed it and who decided it) and `FeeAgreementLine` (standard and agreed amount of each kind of fee; never changed or deleted).
- **Into the fee ledger:** a lower fee becomes a concession of the kind "Fee agreed at admission" for that kind of fee, so the existing concession rules spread it over the instalments (whole rupees, the rest on the last) and keep it when the fee is charged later or corrected. A higher fee becomes **"Agreed extra"** entries, spread the same way (concessions are never worked out on an agreed extra).
- **Approval:** up to the limit (**Data tools → Rules for agreed fees**, `AgreedFeeRule`, from a date; no rule saved = ₹0) a lower fee takes effect at once. More than the limit, or **any higher fee**, waits for the head or the chairman, **never the person who agreed it**. Each agreement keeps the limit that was in force.
- **Until it is approved the standard fee is owed** (nothing is put on hold, so the fees due list, dashboards and receipts stay right). The Fees tab and Collect fees say a lower fee is waiting. If the family has already paid the standard fee, the approved reduction shows as "paid more than owed", handled with the existing "Use the extra amount for other instalments" and refunds.
- **A change later** is a new agreement (with a reason) that replaces the one in force once it takes effect; only the difference is entered. Who agreed, who approved and when are in the activity log (`fee_agreed`, `fee_agreement_approved`, `fee_agreement_refused`).
- **Where to see it:** the Fees tab ("Admission fee agreed": standard, agreed, reason, who approved), the Concessions page (a notice of agreed fees waiting, and a **Fees agreed at admission** tab: every agreed fee of a year with live filters for reason and status, totals less and more, printable), and the home page count of approvals waiting.
- Demo data: `docker compose exec web python manage.py seed_dev_admissions` (one standard admission, one within the demo limit of ₹3,000, one above it waiting for approval).
- Payments come in step 8, so "owed" is everything charged until then.
- Fee ledger is separate from the fee structure: structure says what is due, ledger records what was charged and paid.
- Numbered receipts that cannot be edited. Refunds are separate entries.
- Each institute has its own payment gateway account (Razorpay or Cashfree), so money settles to that institute's bank account. Confirm payments on the server with webhooks.
- Reconcile with bank statements. Ask a CA about GST on any fee item.
- SMS in India needs DLT registration.

## Staff
See `docs/staff.md` for what is built (step 12) and the open questions for the chairman and the CA (working days, leave year, kinds of leave, maternity leave).
- Staff profile, contract, department, designation.
- Attendance (biometric or mobile check-in) and leave types (casual, earned, maternity).
- A person working at two institutes has two separate employment records.

## Payroll
- Monthly run: compute from attendance, leave and salary structure, review, lock, generate payslips. Corrections after locking are new entries.
- India labour codes (in force since 21 Nov 2025): "wages" means basic + dearness allowance + retaining allowance, and allowances above 50% of total pay are added back into wages. Check this when a salary structure is created.
- PF: 12% each from employee and employer, mandatory up to a Rs 15,000 monthly wage ceiling.
- ESI: 0.75% employee + 3.25% employer for wages up to Rs 21,000. An employee who crosses the limit stays covered until the end of the contribution period.
- Also gratuity, TDS on salary with Form 16, and state professional tax.
- All rates, ceilings and slabs are versioned settings with effective dates. Ask a CA to confirm current rules before building.
- Each institute has its own PF/ESI registration, TAN and professional tax registration.

## Data protection (DPDP)
- Each institute is the data fiduciary; the platform acts for them as a processor. Use a data processing agreement.
- Main duties apply from mid-May 2027. Plan for notices, retention periods, 72-hour breach notice, access/correct/erase rights, and verifiable parental consent (educational institutions have some exemptions: get legal advice).
