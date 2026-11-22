# Finance

Design notes, still open to change. Step 8 (fees: payments, receipts, ledger, cash close) is built.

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

## Built in step 8a
- `apps/finance`: MoneyAccount ("Cash in hand" and "Cheques and DDs waiting to clear" are made automatically; bank accounts keep only name, bank and last 4 digits), LedgerEntry (append-only, signed amount; an account's balance is the sum), Payment (amount and details never change; status moves forward), Allocation (which fee line a payment pays; append-only), Receipt + ReceiptCounter (numbers `<institute code>/<financial year>/<5 digits>`, e.g. `ARTS/2026-27/00042`, per institute and April–March year, counter row locked so there are no gaps), ReceiptPrint (every print logged; any print after the first says "Duplicate copy"), ReceiptDetails (legal name, address, phone, optional registration number).
- "Collect fees" (cashier, accountant, head, chairman): find the student (an exact admission number goes straight to them), amount, cash / cheque / DD, check, save, print. Lines are paid oldest first (previous years first), or the person chooses the amount per line. Part and advance payments (instalments charged but not yet due) are allowed; more than the student owes is refused.
- A cheque or DD lowers what is owed when received and waits in "Cheques and DDs waiting to clear"; the receipt says "Subject to the cheque/DD being cleared". Clearing and bouncing come in 8b.
- Cash: today only. Cheque and DD: up to 30 days back (`PAYMENT_BACKDATE_DAYS`), never in the future.
- **Cash limit:** cash of ₹2,00,000 or more from one student in one day is refused (`CASH_LIMIT_PER_DAY`). This follows section 269ST of the old Income-tax Act, 1961. India has a new Income-tax Act, so **the CA must confirm the current rule and section number** before go-live.
- The printed receipt is a page sized for half an A4 sheet (A5). No generated PDF yet.
- **Every print is recorded**, whether from the "Print the receipt" button, Ctrl+P or the browser's menu. The page listens to the browser's `beforeprint` event: it shows "Duplicate copy" if the receipt was printed before, and sends the print record to the server (`navigator.sendBeacon`, or `fetch` with `keepalive`). After printing (`afterprint`) the next print on the same page is a duplicate too.
  - `beforeprint` / `afterprint` are part of the HTML standard and work in current Chrome, Edge, Firefox and Safari (Chrome/Edge 63+, Firefox 6+, Safari 13+). Checked in the Chromium-based browser pane by sending the events; a real print dialog was not opened.
  - Limits: a print dialog that is opened and then cancelled is still recorded as a print (browsers do not tell the page). Two copies of the same receipt page open at the same time can each print without "Duplicate copy" (the server still records the second as a duplicate). With JavaScript switched off, only the button records the print.
- The cashier sees only their own collections ("My collections today", their own receipts on the Fees tab) and cannot see the fees due list.
- "Still to pay" = charges − allocations, on the Fees tab, the fee statement, the fees due list, the collect page and the late fine suggestions.

## Built in step 8b
- **Cheques and DDs waiting to clear** (accountant, head, chairman): "Cleared" (bank account, date) moves the money from "waiting to clear" into the bank account. "Bounced" (date, the bank's reason, check page) takes the money out again and the student owes it again; the receipt stays, marked "CHEQUE/DD BOUNCED". No bounce charge.
- **Bank transfer and UPI to the bank account**: on the same "Collect fees" page, only for the accountant, head and chairman. Needs the bank account and the reference number (UTR); a reference already used on another receipt is refused. Matching with the bank statement comes in step 9.
- **Cancel a receipt** (accountant, head, chairman, with a reason and a check page): the receipt stays visible, marked CANCELLED with the reason; the money is taken out of the account and the student owes it again. Not allowed for a cleared or bounced cheque, a payment partly refunded, or (from 8c) cash already handed over: those need a refund.
- **Paid more than owed** (after a concession, correction or cancellation): the Fees tab shows it with two choices:
  - "Use it for other instalments" (accountant, head, chairman): moves the paid money to the instalments still owed, oldest first. No new money, no new receipt; the history keeps both.
  - "Ask for a refund" (accountant): up to the extra amount. The chairman or head approves or refuses (refusing needs a note). The accountant then records it as paid out from cash or a bank account (bank needs a reference), which prints a numbered refund note (`ARTS/R/2026-27/00001`, its own sequence per financial year).
- Every payment's allocations add up to its amount, less what was refunded from it; a cancelled or bounced payment adds up to 0. The tests check this.

## Built in step 8c: the daily cash close
1. **Hand over my cash** (cashier, accountant, head, chairman): shows everything the person collected and has not handed over: cash receipts, less cash refunds they paid out (the **cash expected**), and the cheques/DDs to hand over. They count the cash, write the total, and add a note if it is different from what is expected. A check page comes before saving, then a printable **cash handover slip** with signature lines. One person can hand over more than once a day; each handover takes everything not yet handed over.
2. **Count** (accountant, head, chairman): someone other than the person who handed it over counts the cash. So the accountant's own handover is counted by the head, the chairman or another accountant. Any difference from the expected amount needs a note, and is written in the money book as "Cash short or over" on "Cash in hand", so its balance matches the real cash.
3. **Pay into the bank**: tick one or more counted handovers, the bank account, the date and the deposit slip number, then a check page. The money book shows the total going out of "Cash in hand" and into the bank account.
- A **cash receipt in a handed-over close can no longer be cancelled**. The message says so and points to a refund on the student's Fees tab. (A refund needs "Paid more than owed": for a receipt on the wrong student, first cancel the instalments it paid, then ask for the refund.)
- **Today's money** (accountant, head, chairman), one institute and one day at a time: collected by how it was paid and by person, refunds paid out, cash not yet handed over (by person), handovers waiting to be counted, counted cash not yet in the bank, differences found that day, cheques waiting to clear, and the balance of each money account. The month view, fees still owed in all, and the chairman's view of all institutes are step 10.

## Dashboards (step 10a)
- **One rule for "still to pay"** everywhere (`apps/fees/accounts.py`): for each fee line (one instalment of one fee, or one late fine), its charges minus what is paid on it. A line paid for more than it costs is "Paid more than owed" and is not taken off other lines. The Fees tab (`summary()`), the fees due list and the dashboards (`student_balances()`, two grouped queries for the whole institute) all use it, so they always show the same amounts.
- **"At a glance"** on the home page, by main role: head/chairman (collected today, still to pay this year, students with fees overdue, approvals waiting), accountant (collected today, cash not yet handed over, cheques waiting, handovers to count), cashier (only their own collections today and this month, their cash not yet handed over), registrar (studying students, new admissions, students with documents missing, documents waiting to be checked).
- **Dashboard pages** (menu "Dashboard"): Money (chairman, head, accountant: `finance.today`), Students (chairman, head, registrar: `dashboard.students`), Scholarships (chairman, head; the accountant sees only paying back). Period: today, a month, or the academic year. Every page shows "Figures as of <date and time>" on screen and on paper, and prints cleanly.
- **Overdue** = the last day to pay has passed (late-fine grace days are not used). **Collected** = payments received in the period (not cancelled), then bounced cheques and refunds as separate lines, then the net.
- Nothing is stored: every figure is worked out when the page opens. With 3,000 fake students (about 12,000 fee entries) the money figures take about 0.05 seconds; the number of queries does not grow with the number of students (tested).
- "Income against expenses" is a placeholder until the expenses step.

## The chairman's view of all institutes (step 10b)
- "All institutes" (`/dashboard/all-institutes/`, permission `combined.view`, chairman only): for each institute of the group, collected today / this month / this academic year (net), still to pay, overdue (amount and students), studying students, and scholarships to be paid back, with a total row. Each row has "Open this institute". The chairman's home page starts here, and shows the money table at the top once an institute is chosen.
- **Safe by design** (`apps/dashboards/combined.py`):
  - Which institutes: only the active institutes of the groups where the person holds a group-wide role with `combined.view`. Nothing is taken from the address bar.
  - How: one institute at a time inside `tenant_scope(institute)`, with the same figure functions as that institute's own dashboard. It never uses the unfiltered `unscoped` managers (a test fails if it does).
  - Read-only: the page accepts only GET, and the figures are worked out inside a PostgreSQL READ ONLY transaction (inside another transaction, a savepoint that is always rolled back), so nothing can be saved. Each opening is written to the activity log before the read-only part.
  - Tested: the other group's chairman sees only their institute; heads, accountants, cashiers and the system administrator are refused; POST is refused; opening the page writes only the activity-log line; the database refuses a write inside the read-only part.
- **Timings** (3,000 fake students per institute, about 1,000 scholarship applications each, rolled back afterwards; best of 3): Students dashboard 0.02 s, Scholarships dashboard 0.01 s, Money dashboard 0.03 s, All institutes (two institutes) 0.04 s.

## Open questions for the chairman and the CA
- Are pre-printed paper receipt books used today? If so, how should the portal's numbers relate to them?
- Which printer is at the counter (A4 laser, A5, or a small receipt printer)?
- Does the office keep a copy of each receipt? (An "Office copy" print option could be added.)
- Do the institutes charge for a bounced cheque? (No charge for now.)
- May parents pay ahead of the charged fees (for example next year's fee before it is charged)? (Refused for now.)
- The cash limit: confirm the current rule and section under the new Income-tax Act.
- Do the institutes use Tally? If so, do they want an export to it?
- Are the institutes trusts or societies? That brings special accounting and donation-receipt rules.
- How does money reach the bank today?
