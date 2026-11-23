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
