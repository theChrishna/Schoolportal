# Screen guidelines (draft until locked)

The people using this portal are mostly older office staff, the chairman and institute heads, who are not comfortable with software. **Ease of use is a main requirement.** Every new or changed screen follows these rules.

## Who uses it, and how
- Staff use **desktop or laptop computers**, not phones. A layout for phones is not a priority now (pages must still not break on a smaller window).
- Screens are in **English first, with an option for Hindi**. Hindi translations will be added later if staff struggle with English, so every visible word must be translatable.
- **Many staff cannot use Excel.** Daily work happens in simple on-screen forms. Imports and bulk uploads are for one person (an administrator or helper), not for everyone.
- **Lists and reports can be viewed on screen and printed (or saved as PDF).** An Excel download may be offered as well, never instead.

## Reading and clicking
- Base text size **18px**. **Nothing on screen is smaller than 18px**, including tables, labels, help text and badges (paper has its own sizes). See "Text and numbers".
- **Strong contrast**: dark text on a light background (light text on near-black in dark mode); no faint text for anything the user must read. Use only the colour names in `:root`: each has a light and a dark value, both contrast-tested.
- **Large buttons and click targets** (at least about 44px high). Links inside tables get enough space so the wrong one is not clicked.
- **No drag and drop, no menus that only appear on hover, no icons without words, no double clicks.** Everything is a single click on something that has a written label.

## Words
- **Plain everyday words** in everything the user sees: labels, buttons, messages, emails, printouts. No technical terms or short forms (write "Admission number", not "Adm. no."; "Copy 2", not "v2").
- **Status is always shown as a word**, never only as a colour, strike-through or icon.
- **Error messages say what went wrong and how to fix it**, e.g. "This admission number is already used by Asha Kumari. Check the number, or open her record." Never show system messages such as "Select a valid choice".
- **Risky actions** (removing, rejecting, marking repayment due, anything hard to undo) get a **confirmation written in plain words that says exactly what will happen**, on its own page or panel — not a small browser pop-up.

## Layout
- **One main action per screen**, with a clearly named button ("Save student", "Add guardian", "Mark as repaid"). Other actions are visibly secondary.
- **List pages start with a big search box.** Filters come after it and are optional.
- **Menus and tabs show only what the user's role needs.** Tools used by one administrator (imports, bulk uploads, settings) live on **Setup**, not on daily screens.
- Where people enter many records in a row, offer **"Save and add next"**.

## Page frame and width (decided 24-11-2026, `docs/design-reference.md`)
- **Sidebar on the left edge** (`--sidebar-width`, about 300px), a **slim top bar** (where you are working, Change institute, language, Sign out), and the page in the rest of the screen. The 80% page width is gone.
- The page fills the space beside the sidebar up to **`--content-max`** (about 1800px) on very large screens. Forms, single fields, search boxes and running text keep a readable width (`--form-width`, `--text-width`), so a single box never stretches across a wide screen. Tables and lists use the whole page width.
- **The sidebar** (`apps/core/navigation.py`, the one list): every item is an **icon and its words**, never an icon alone; the current page has a tint, bold words and `aria-current`; a section (Collect fees, Staff and leave, Money and reports) shows its own pages only while you are in it, with no open/close toggles; Setup comes after a line; "Signed in as" and Change my password sit at its foot. Each person sees only what their role allows.
- **Profile menu (top right, decided 24-11-2026):** a button that is the profile icon (accessible name "My account: name", tooltip "My account"; the name and email are at the top of the panel). A click, never hover, opens a panel under the top bar with their name, email, role and the institute they are working in (never another institute's), then Language (each language in its own words, the current one marked), Appearance (Light, Dark, Match my computer), Change my password, Make the menu narrow / wide, and Sign out. Escape (focus returns to the button), a click elsewhere or tabbing out closes it; it is a plain disclosure, so Tab goes through the items. Below 700px it is a full-width panel with taller rows. Without scripts the button is a link to **My account** (`/accounts/me/`), which lists the same items. The items are one list, `apps/accounts/profile.py` (`ITEMS`; adding one is one line, each with a rule for when it applies). The institute switcher and the full access banner stay in the top bar. Signed-out pages keep a language link (no profile menu). Nothing of this prints.
- **Narrow menu (each person's choice, decided 24-11-2026):** "Make the menu narrow" in the profile menu turns it into a strip of icons (`User.narrow_menu`, **off by default**, saved per person). It opens **over the page** (the page never moves) after resting the pointer on it for 0.15s, when the keyboard reaches it (Tab), or with "Show the menu"; it closes 0.3s after the pointer leaves, when the keyboard leaves, on Escape, or with a click elsewhere. The words stay in the page for screen readers. Wide screens with scripts only; "reduce motion" opens it at once. This is the one deliberate exception to "never an icon alone" and "no menus that only appear on hover" (it also opens with Tab and a click).
- **Below 1100px** (small screens, or 200% zoom) the sidebar is behind a **Menu** button in the top bar; Escape closes it and returns to the button. Without scripts the sidebar simply shows above the page.
- **"Skip to the page"** is the first thing the Tab key reaches on every page.
- **Paper:** no sidebar, top bar, banner or buttons; the institute name and "Printed on … by …" at the top.
- Checked at 1366 and 1920 pixels wide, at 200% zoom and at phone width: no page scrolls sideways and the text stays at 18px. Very wide tables (the monthly attendance sheet with 31 days) scroll inside their own box; the page itself never does.

## Page title area
- Every page starts with the same piece, `{% page_title %}` (`apps/core/templatetags/page.py`, `templates/_page_title.html`): a **back link in words** ("← Students"), the page's **only top heading**, **one quiet line** under it when it helps (`{% lead %}`), and the **actions** (`{% actions %}`), main action first. Actions are hidden on paper.
- Exceptions: focused panels (sign-in, error pages, "Is this right?" confirmations) are one card with the heading inside; printed documents (receipt, refund note, cash handover slip, fee statement, blank attendance sheet) keep their own letterhead.

## Colours, focus and icons
- Colours are named settings at the top of `static/css/site.css` (accent: Peacock teal). Never type a colour in a rule; a test checks every text and edge pair for contrast (text 4.5:1, field edges and focus 3:1).
- **One 3px focus ring** on every control (`:focus-visible`).
- **Icons:** Lucide, self-hosted (`apps/core/icons.py`, `{% icon "name" %}`), always next to their words.

## Text and numbers (typography, decided 24-11-2026, `docs/design-reference.md` section 9)
- **Fonts:** Inter for English, numbers and ₹; Noto Sans Devanagari for Hindi; one CSS family, "Portal Sans" (`static/fonts/README.md`). Both SIL OFL, self-hosted, never from a CDN.
- **Sizes** (`--text-*` in `site.css`): body, labels, buttons, tables and help **18px**; sub-heading 20px; section title 24px; page title **36px**; big figures 32px. Help and labels are told apart by **weight and colour**, never by a smaller size.
- **Weights:** 400 body, 500 labels and menu items, 600 headings, buttons, table headers and the current menu item, 700 big figures.
- **Hindi:** never tighten Hindi letters (letter-spacing 0); taller lines for Hindi headings, menu items and body. Mark any Hindi part of an English page with `lang="hi"`.
- **Numbers:** equal-width digits in every table and figure. **Money columns are right-aligned**, header included: give the `<th>` and `<td>` the class `money` (a test checks every money column has its header marked).
- **Money text:** `{{ amount|inr }}` on screen only (₹, Indian grouping, the real minus sign −). **Exports (CSV, Excel) and calculations always use the plain number**, which keeps the ordinary hyphen-minus; never put `|inr` text into an export.
- **Checking:** `/dev/type-sample/` (development only) shows English and Hindi side by side: headings, the menu with long Hindi labels, a table with money.

## Live search and live filters
- Every list with a search box or filters updates **without pressing Search**: typing updates the list after a short pause (about 0.3 seconds, older requests are cancelled); a dropdown, tab or tick box updates it straight away. The Search button stays, and every page works without JavaScript (filter-only pages keep a "Show" button for that case).
- **Dates and amounts** update the list only when the value is complete and valid (a full DD-MM-YYYY date, a whole amount), never on every keystroke.
- The typed text, the cursor and the focus never move: only the results below the form change. The "12 students found" line updates and is read out by screen readers (`aria-live`); "Searching…" shows while the list loads. When the heading depends on the filters ("Fees due by 15-01-2027"), it changes too, and so does the browser tab title (the live answer starts with a `<title>`; the full page uses the same text).
- The page address follows the search and filters, so Print, Back and bookmarks keep the same results. A change starts again at page 1; changing page keeps the search.
- **Dashboards** refresh when the period, month or year changes, once for several quick changes (`data-live-wait`). They only read.
- The **monthly attendance sheet** keeps its sideways scroll position when the month or department changes.
- **Money screens only show.** A live refresh never changes a record: Collections and Today's money answer GET only.
- **One shared piece**, reused by every list (never copy it into a list):
  - `apps/core/live.py`: `live_list(request, page_template, results_template, context, found=..., heading=...)` renders the whole page, or for a live request only the results part. The live request goes to the **same view**, so the permission check and the institute filter are always the same code.
  - `templates/_live_form.html` (attributes of the filter form), `templates/_live_list.html` (status lines and results box), `templates/_live_pages.html` (page links), `templates/_live_results.html` (what a live request gets).
  - `static/js/live.js`: when to send; date and amount checks (`data-live-value="date"` / `"amount"`); tabs that belong to a list (`data-live-tab`); keeping sideways scroll (`data-keep-scroll`); single-dropdown pages (`data-auto-submit`); suggestions.
  - To add a list: split the page into the full template and a `_results.html`, put `{% include "_live_form.html" %}` in the filter form and `{% include "_live_list.html" %}` where the results go, and return `live_list(...)` from the view. Add a test that someone from another institute, or without the role, sees nothing through the live results (`apps/core/tests/test_live_lists.py`).
- **Single-dropdown pages** (fees setup, a student's Fees tab, a staff member's monthly tab) reload the whole page when the choice changes. There is no button to press.
- **Suggestions only suggest.** On **Collect fees**, an exact admission number plus Enter still goes straight to the student. While typing, matching students are suggested under the box with admission number, name, class and father's name; a student opens only after a click, or Enter on a highlighted suggestion. A **student picker inside a form** (Add a scholarship application) works the same way, but picking only fills in the admission number: it never sends the form or picks a person by itself. Suggestion requests never follow a redirect.
- Built with HTMX 2.0.11, self-hosted in `static/vendor/htmx-2.0.11/` (licence 0BSD, from the official npm package; checksum checked against the registry). No outside CDN.
- HTMX keeps no copy of pages in the browser (`historyCacheSize: 0`): Back reloads the page from the server, so student details are never stored in the browser. Only the current page address is kept in the tab's session storage, which is cleared when the tab closes.
- Lists that refresh live: students, staff, scholarships, must pay back / paid back, fees due, concessions, collections, today's money, students with missing documents, who can use the portal, monthly attendance sheet, holidays, the Money / Students / Scholarships dashboards. Suggestions: Collect fees, Add a scholarship application.
- Not live: cheques, refunds and hand-overs have no filters yet (see `docs/TODO.md`); "Move students to the next year" keeps its choose → check → save steps; the exam "find a mark to correct" box opens one record; daily staff attendance is a form; the chairman's "All institutes" view has no filters.

## Empty lists
- A list with **nothing in it yet** never shows an empty table or a page of zeros. It shows one box: one plain sentence that says why it is empty, and the **one next action** as a button ("Add a student", "Add the academic year"). The button shows only to people who may do it; others read who does it ("The chairman or the head adds these first").
- When something must exist first, the box asks for that, in order: the academic year, then the classes (`apps.core.onboarding.basics_missing()`), the leave year, then the kinds of leave, a scholarship scheme before scholarships, and so on.
- **Nothing yet is not "nothing matches".** When records exist but the search or filters leave none, the list says so and offers "Clear the search". Live lists are told apart by `live_list(..., nothing_yet=...)`, worked out before the search and filters.
- While a list has nothing yet, its search box and filters are hidden: there is nothing to search.
- Money pages show one box until the first fee is collected (`{% no_money_yet %}`, `apps/finance/templatetags/money_pages.py`); staff, attendance and leave until the first staff member is added (`{% no_staff_yet %}`, `apps/staff/templatetags/staff_pages.py`).
- One shared piece, in `apps/core/templatetags/page.py`:
  - `{% empty_state url=... label=_("...") perm="..." %}One sentence.{% endempty_state %}` (`templates/_empty.html`, marked `data-empty="nothing-yet"`). `perm` is a permission in the active institute (`platform:<perm>` for a platform one); left out, everyone who can see the page gets the button.
  - `{% no_match %}` or `{% no_match _("No staff match your search.") %}` (`templates/_no_match.html`, `data-empty="no-match"`).
- Tests: `apps/core/tests/test_empty_portal.py` (`EMPTY_LISTS`) opens each list empty as each role and checks the box and its button. Add a row when a new list is built.

## Formats
- Dates are shown and typed as **DD-MM-YYYY** (e.g. 05-08-2007). Date fields accept 05-08-2007, 05/08/2007 and 05082007 (exactly 8 digits); never rely on the browser's date picker format.
- **Fixed-format boxes** (`static/js/inputs.js`, marked with `data-format`): the person types only the digits and the box adds the hyphens.
  - **Dates** (`data-format="date"`, set by `DateDMYInput`, so every `DateDMYField` has it; hand-written date boxes add it themselves): `12122005` becomes `12-12-2005`. A hyphen, slash or dot typed after a single digit pads it (`5-` becomes `05-`). A pasted `5/8/2007` or `2005-12-12` is tidied. Letters are dropped and the box holds 10 characters. While deleting nothing is padded, so a digit in the middle can be retyped. The cursor stays where the person is editing.
  - **Phone numbers** (`data-format="phone"`, `PhoneInput`): digits only, at most 10, shown as plain digits (`9876543210`, no spaces). A pasted `+91` or leading `0` is dropped. Use `PhoneInput` for every mobile number box.
  - **The script only helps the typing.** An impossible date (31-02-2007) is not fixed in the script: the server gives the normal plain-words error, and every value is checked again on the server (`DateDMYField`, `normalize_phone`). Pages work without JavaScript.
  - It listens before `live.js`, so live date filters still refresh only when the date is complete and valid.
  - Not fixed-format: admission numbers, staff numbers, cheque numbers and bank references (each institute has its own format), amounts, and the institute's own phone on receipts (it may be a landline).
  - Formatting rules are tested with `node apps/core/tests/inputs.test.js`.
- Money is shown as **₹ with Indian digit grouping** (₹1,23,456.00), a negative amount with the real minus sign (−₹500.00). See "Text and numbers".
- **Printable pages** where useful (lists, profiles, checklists, problem lists): a "Print" button and a clean print layout that also works with "Save as PDF".

## Plain-words glossary
Use these words on every screen, message and printout. Check new words with a staff member before adding them here.

| Instead of | Write |
|---|---|
| **People and roles** | |
| Platform admin | System administrator |
| Institute head | Head of institute |
| HR | Staff office (HR) |
| Guardian | Parent or guardian |
| Primary contact | Main contact |
| Relation | Relation to the student |
| **Students** | |
| Adm. no. | Admission number |
| Active | Studying |
| Left | Left the institute |
| Alumni | Completed the course |
| Entered in error | Added by mistake |
| Change status | Update study status |
| Edit details | Change details |
| Import students | Add many students from a file |
| **Documents** | |
| Document type | Kind of document |
| Document types (page) | Documents we collect |
| Category | Used for |
| Academic (category) | Studies |
| Required | Must have |
| Several per student | More than one allowed |
| Upload document | Add a document |
| Replace | Upload a new copy |
| Version, v2 | Copy, Copy 2 |
| Verify / Verified | Mark as checked / Checked |
| Waiting for verification | Waiting to be checked |
| Reject / Rejected | Mark as not acceptable / Not acceptable |
| Rejection reason | What is wrong |
| History (of a document) | All copies and who opened them |
| Bulk upload | Add many scanned documents at once |
| Type code | Short code (used in file names) |
| **Access** | |
| Access management | Who can use the portal |
| Give access | Give someone access |
| Scope, Where | Works at |
| Whole group | All institutes in the group |
| Whole platform | The whole system |
| Removed (history) | Past access |
| **Academic year and classes** | |
| Academic year (setup page) | Academic years |
| Start / end date | First day / Last day |
| Active year | Current year |
| Enrolment | Class (for a year); history: Class history |
| Promote / Promotion | Move students to the next year; Move up |
| Detain / Retain | Repeat this class |
| Next class | Moves up to |
| Terminal class | Last class of the course |
| Class mapping / migration | Check class names; Class it becomes |
| Merge | Join (names joined) |
| Not enrolled | No class yet |
| **Fees** | |
| Fee head | Kind of fee |
| Fee structure | Fee structure (the page); The fee of each class |
| Mandatory / optional fee head | Every student of the class / Only students who take it |
| Due date | Last day to pay |
| Instalment schedule | Instalment plan |
| Percentage | Share (%) |
| Generate / raise invoices, demand | Create the fee charges |
| Charge, debit entry | Fee entry |
| Adjustment | Correction of the fee |
| Waiver / discount | Concession |
| Penalty | Late fine |
| Outstanding / dues | Owed / Fees due |
| Write off / reverse instalment | Cancel an instalment |
| **Money** | |
| Payment mode | How it was paid |
| Tender / collect payment | Collect fees |
| Allocation | What it pays; How much for each instalment |
| Balance due | Still to pay |
| Credit / excess | Paid more than owed |
| Reprint | Print again (duplicate copy) |
| Payer | Received from |
| Ledger | Money book (ledger) |
| Realised / honoured (cheque) | Cleared |
| Dishonoured (cheque) | Bounced |
| Void (receipt) | Cancel the receipt |
| Re-allocate a credit | Use it for other instalments |
| Refund voucher | Refund note |
| Cash close / cash submission | Hand over my cash; cash handover slip |
| Cash verification | Count the cash |
| Variance / discrepancy | Difference (cash short / cash over) |
| Bank deposit | Pay into the bank; deposit slip number |
| Cash dashboard | Today's money |
| KPI / metrics / widgets | At a glance; big numbers |
| As at / timestamp | Figures as of <date and time> |
| Outstanding (dashboard) | Still to pay; Overdue (last day to pay has passed) |
| **Staff** | |
| Employee / employee ID | Staff member / staff number |
| Employment type | Kind of job |
| Relieved / terminated / resigned | Left the institute |
| Rejoined | Joined again |
| Weekly off | Weekly day off |
| Unmarked / pending | Not marked |
| Bulk mark present | Mark everyone present |
| Muster roll / attendance register | Monthly attendance sheet |
| **General** | |
| Log out | Sign out |
| Select institute | Choose the institute you are working in |
| Preview | Check before saving |
| Rows | Lines (in a file) |
| Errors / Warnings (in an import) | Problems / Things to check |
| Template (file) | Empty file to fill in |
| Confirm | Yes, … (say what will happen, e.g. "Yes, remove access") |
| Cancel | No, go back |

## Sessions
- The login lasts long enough for a working day on an office computer, so people are not signed out in the middle of their work, and a clear **Sign out** button is always visible.
