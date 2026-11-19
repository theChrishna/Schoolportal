# Fees, staff and payroll (later steps)

## Fees
- Fee structure per institute, class and year. Heads: tuition, transport, hostel, exam fees.
- Concessions (sibling, staff ward, RTE), late fines, instalment schedules.
- Fee ledger is separate from the fee structure: structure says what is due, ledger records what was charged and paid.
- Numbered receipts that cannot be edited. Refunds are separate entries.
- Each institute has its own payment gateway account (Razorpay or Cashfree), so money settles to that institute's bank account. Confirm payments on the server with webhooks.
- Reconcile with bank statements. Ask a CA about GST on any fee item.
- SMS in India needs DLT registration.

## Staff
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
