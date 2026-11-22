# Students and documents

## Student
- Profile: full name (one field, as in official records), date of birth, class and section, admission number, status.
- Status: active, left, alumni, or "entered in error" (for duplicates or mistakes; hidden from lists, kept with its history). Changes only follow allowed paths (`apps/students/status.py`), need a reason, and are kept as history. Students are never deleted.
- Admission number is unique within an institute, ignoring students marked "entered in error" (so the number can be reused).
- Class and section come from the student's class for the current academic year (Enrolment). Each year has its own row, and a change by hand (with a reason) ends the old row and adds a new one, so the profile shows the full class history.
- New students (by hand or from a file) are put in a class of the current year. There must be a current year with its first and last day filled in.
- Once a year the chairman or head moves students to the next year, one class at a time: Move up (default), Repeat this class, Completed the course (default for the last class), Left the institute. A check page comes before saving. The registrar cannot do this.
- Students added before classes existed keep their typed class name until "Check class names" (Data tools) turns the names into classes. Different spellings of one class are joined there first.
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

### How it is built (step 5)
- Each document type has a **category** (admission, identity, academic, fees, scholarships, other). Category limits in `apps/core/roles.py` decide who can view and upload: the accountant only fees and scholarships; the registrar everything except scholarships.
- Document types are managed by the chairman and the head (`documents.types`).
- Each upload is a new **version**; status (uploaded → verified or rejected, with a reason) belongs to each version. Replacing adds a version and keeps the old one. Nothing is deleted.
- Files: PDF, JPG or PNG, up to 10 MB (`DOCUMENT_MAX_BYTES`); images up to 8000 px on the longer side (`DOCUMENT_MAX_IMAGE_SIDE`). The real file content is checked, not only the extension.
- Storage: private S3-compatible bucket (SeaweedFS in development, since MinIO no longer publishes container images), random file names. Opening a file goes through a permission check, writes a `document_opened` audit entry, and redirects to a link valid for 60 seconds (`DOCUMENT_LINK_SECONDS`).
- Bulk upload: a zip with files named `<admission number>__<type code>.<ext>` (e.g. `ARTS-00003__TC.pdf`). Every file is checked and shown in a preview; nothing is saved until every error is fixed, then all files are added at once, waiting for verification. The zip is kept in private storage only until confirm, cancel or 24 hours.
- For now the uploader may also verify. Postponed safeguards are in `docs/LOCK-LATER.md`.

## Retention
Do not delete a student's profile or documents while a scholarship repayment is still due, even if the student has left.
