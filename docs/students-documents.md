# Students and documents

## Student
- Profile: full name (one field, as in official records), date of birth, class and section, admission number, status.
- Status: active, left, alumni, or "entered in error" (for duplicates or mistakes; hidden from lists, kept with its history). Changes only follow allowed paths (`apps/students/status.py`), need a reason, and are kept as history. Students are never deleted.
- Admission number is unique within an institute, ignoring students marked "entered in error" (so the number can be reused).
- Class and section are plain text for now. A Class table and per-year enrolment come before fees (see `docs/TODO.md`).
- Bulk import from Excel/CSV creates new students only, with a preview and error check before saving. The checked rows are kept for 24 hours at most.
- Guardians linked to the student (a guardian can have several children). Guardians are stored as records on the student profile and do not log in.
- Clicking a student opens their profile with tabs: Details, Documents, Fees, Scholarship, Attendance.

## Documents tab
The chairman wants every document for a student available from their profile.

- **Document types** are set per institute (birth certificate, previous marksheet, transfer certificate, photo, ID proof, address proof, income certificate, scholarship application, signed undertaking, fee receipts, letters).
- **Checklist:** each institute marks which types are required. The profile shows "5 of 7 submitted".
- **Status per document:** uploaded, verified, rejected. Record who verified and when.
- **Upload:** office staff only.
- **Versions:** replacing a document keeps the old one in history.
- **Storage:** private. Open only through a permission check that returns a short-lived link.
- **Access log:** record who opened which file and when.
- **Bulk upload:** a way to load existing papers in batches for current students.
- Avoid storing full Aadhaar copies unless a rule requires it. If stored, mask and encrypt.

## Retention
Do not delete a student's profile or documents while a scholarship repayment is still due, even if the student has left.
