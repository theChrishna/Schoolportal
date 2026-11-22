"""
Signals other parts of the portal listen to (scholarships updates its exam conditions).

attendance_marked(request, exam, marks, correction_reason, note)
    Sent after marks are saved: `marks` is a list of ExamAttendance rows.
    `correction_reason` is "" for a new entry, or the reason when one mark was corrected.
    `note` is set when absent students are added from another sheet (e.g. 'From the sheet "Hall 2"').
"""

from django.dispatch import Signal

attendance_marked = Signal()

# Functions (attendance, to_status) -> message or None that can refuse a correction,
# e.g. scholarships: "the scholarship has already moved past Absent from exam".
CORRECTION_GUARDS = []
