# Finance

Design notes. Not built yet, and still open to change.

## Principle
- One **append-only ledger** per institute, and every money source feeds into it.
- Dashboards and reports only **read** the ledger. They never keep their own totals.
- Entries are **never edited or deleted**. A mistake is fixed with a cancellation or reversal entry, and both the original and the correction stay visible.

## Money sources
| Source | How it reaches the ledger |
|---|---|
| Online payment (UPI, card, netbanking) | Automatic, created when the payment gateway confirms the payment (server-side webhook) |
| Cash at the counter | Entered by an employee, with a numbered receipt |
| Cheque or DD | Entered with its number and date. Status is "pending" until it clears. A bounced cheque gets a reversal entry |
| Direct bank transfer or UPI to the bank account | Matched against an uploaded bank statement (CSV/Excel) |

Automatic bank feeds are out of scope for now.

## Cash controls
- **Receipt numbers** run in sequence per institute and per financial year (April to March). Receipts are never deleted. A wrong receipt is cancelled with a reason and stays visible.
- **Cashier role**: can collect cash and print receipts, and sees only their own collections.
- **Daily cash close**:
  1. The cashier submits the day's cash.
  2. The accountant counts and verifies it.
  3. The accountant marks it deposited in the bank.

  Any difference between expected and counted cash is recorded.
- **Reprinted receipts** are marked "Duplicate copy".

## Receipt
- A PDF showing the institute's legal name, receipt number, date, student, fee heads, amount, payment mode and who collected it.
- Created at the moment of payment, and not editable afterwards.
- A verification QR code is optional and can come later.

## Dashboard
Per institute, for today and for this month:
- Collection by payment mode
- Cash in hand, and cash waiting to be deposited
- Pending fees
- Income against expenses

The chairman also gets a combined, read-only view across all institutes in the group.

## Accounts
- **Money accounts**: cash in hand, each bank account, and the gateway balance (collected but not yet settled to the bank).
- **Categories** for income and for expenses.
- **Expenses** have an attached bill. Large amounts need approval.
- **Salaries** from payroll become expense entries.

## Open questions for the chairman and the CA
- Do the institutes use Tally? If so, do they want an export to it?
- Are the institutes trusts or societies? That brings special accounting and donation-receipt rules.
- How does money reach the bank today?
