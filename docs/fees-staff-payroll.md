# Fees, staff and payroll (later steps)

## Fees
- Fee structure per institute, class and year. Heads: tuition, transport, hostel, exam fees.
- Concessions (sibling, staff ward, RTE), late fines, instalment schedules.

### Fee structure and fee charges (step 7b, built)
Set up by the chairman or head on Setup → Fee structure (`fees.setup`), in this order:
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
- **The fee for the year is ONE total** (changed 24-11-2026; it was one agreed amount per kind of fee). Beside the standard total (shown for reference, kind by kind) there is a large tick box **"Same as the fee structure (₹…)"**, ticked to start with, and one box **"Total fee agreed for this student"**.
  - While ticked, the box shows the standard total and cannot be typed in; no reason, no approval. Unticking opens it; a typed total equal to the standard ticks the box again (when the person leaves the box). Without scripts the box is always typeable and the server ignores it while the tick is on.
  - Only `fees.agree` (draft: head, chairman, accountant) can untick it. The registrar sees it ticked; a total sent anyway is ignored. The accountant can change the total later on the Fees tab.
  - The standard total follows the class, the optional fees (transport, hostel) and the **date of admission**: a mid-year joiner's total covers only the instalments they are charged. The live fee table refreshes the ticked amount.
  - A reason is needed only when the total differs (child of a staff member, brother or sister in the institute, agreed with the family, other, plus a few words). Scholarship is not a reason.
  - A total different from the standard gets a short check page: the choice, the standard and agreed totals, the difference, who decides, and **the split by instalment** that will be charged.
- **The split:** the portal splits the agreed total over every charged instalment of every kind of fee, in the same proportions as the standard amounts, in whole rupees, with the remainder on the last instalment (`agreements.share`, `split_total`; never below ₹0). **"Advanced: split by kind of fee"** lets staff choose the amount of each kind of fee for the rare case that needs it; it must add up exactly to the total, and each kind is spread over its own instalments the same way.
- **Records:** `FeeAgreement` (one per student and year in force, with `basis` = "Same as the fee structure" or "Agreed amount", `split`, status, both totals, the limits in force, who agreed and who decided) and `FeeAgreementLine` (one per instalment of each kind of fee: the standard and the agreed amount; never changed or deleted). **Every admission with a class and a fee records one**, so reports can tell the fee structure from a negotiated amount that happens to match. A "same as the fee structure" record stores no amounts: the student follows the fee structure, also when it is corrected.
- **Into the fee ledger:** where an instalment's agreed amount is below its fee, a concession of the kind "Fee agreed at admission" takes off the difference; where it is above, **"Agreed extra"** entries add it. The amounts come from the stored lines (`accounts.concession_targets`, `agreements.extra_targets`), so the check page, the Fees tab and the receipts never differ by a rupee, and a **negotiated total stays fixed** if the fee structure is corrected later. One concession record per kind of fee with a reduction is kept for the reports. Other concessions (sibling, staff ward…) still come off the agreed total.
- **Approval is judged on the total:** up to the limit less (`AgreedFeeRule.approve_up_to`) and the limit more (`higher_up_to`, draft ₹0 = a higher total always waits, so a typing slip is always seen) it takes effect at once (**Setup → Rules for agreed fees**, from a date; no rule saved = ₹0 for both). Beyond that it waits for the head or the chairman, **never the person who agreed it**. Each agreement keeps the limits in force when it was made.
- **While it waits the fee in force (the fee structure) is owed.** The Fees tab and Collect fees show Total payable, Paid so far and Balance on it, with one line: "Agreed total ₹X is waiting for approval since … If it is approved, the balance becomes ₹Y", and Collect fees says to take only what the family agreed to pay. Once approved, the reductions or extras are entered; payments stay where they are, and an instalment that is now overpaid shows as "Paid more than owed" ("Use the extra amount for other instalments", or a refund). If refused, the fee structure stays.
- **"Change the agreed total"** (Fees tab, `fees.agree`): a new total with a reason (or the tick back to the fee structure), a check page, the same approval rules. It replaces the one in force once it takes effect; **only the difference is entered, spread over the instalments not yet paid in full** (`agreements.spread_change`; all paid: on the last one).
- **Total payable, Paid so far, Balance** (`accounts.summary`: payable = every charge of the year, balance = payable − paid) on the Fees tab, the Collect fees header and Fees due (and its Excel file), always from the same functions.
- **The first deposit** is never a record without a receipt: after "Save student", a person who collects fees goes straight to **Collect fees for that student** ("Take the first payment now, or open the student's page"), the usual flow with its payment type and a numbered receipt (cash goes into the hand-over), and the receipt then offers "Add the next student". Taking no deposit never blocks the admission; the registrar goes to the student's page.
- **Agreements made before the single total** were marked "Older agreement, by kind of fee" by the migration: they keep their one line per kind of fee and the old rule (a yearly reduction per kind spread over its instalments), and read as single totals on every screen.
- Who agreed, who approved and when are in the activity log (`fee_agreed` with basis, split, totals and limits; `fee_agreement_approved`, `fee_agreement_refused`).
- **Where to see it:** the Fees tab ("Total fee agreed"), the Concessions page (a notice of totals waiting, and a **Fees agreed at admission** tab: agreed totals of a year by default, or the admissions at the fee structure, with live filters, totals less and more, printable), and the home page count of approvals waiting.
- Demo data: `docker compose exec web python manage.py seed_dev_admissions` (fee structure; lower within the demo limit of ₹3,000; lower above it, waiting; higher, waiting; split by kind; and one first deposit of ₹5,000 with a real receipt).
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
