"""
Pages for development only. They are not registered unless settings.DEBUG is on (config/urls.py), and each view
refuses with "not found" if DEBUG is off, so they can never appear in production.
"""

from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.shortcuts import render
from django.views import View

# Sample Hindi for checking the fonts (docs/design-reference.md "Typography"). NOT translations: the portal's real
# Hindi text goes in locale/hi/LC_MESSAGES/django.po and is checked by a native speaker.
MENU = [
    ("house", "Home", "गृह"), ("hand-coins", "Collect fees", "फ़ीस जमा करें"),
    ("user-plus", "New admission", "नया प्रवेश"), ("graduation-cap", "Students", "विद्यार्थी"),
    ("indian-rupee", "Fees due", "बकाया फ़ीस"), ("folder-open", "Documents", "दस्तावेज़"),
    ("award", "Scholarships", "छात्रवृत्ति"), ("clipboard-list", "Exams", "परीक्षाएँ"),
    ("users", "Staff and leave", "कर्मचारी और छुट्टी"), ("calendar-days", "Monthly attendance sheet", "मासिक उपस्थिति पत्रक"),
    ("file-check", "Cheques and DDs", "चेक और डिमांड ड्राफ़्ट"), ("banknote", "Hand over my cash", "मेरी नकदी सौंपें"),
    ("chart-column", "Money and reports", "पैसा और रिपोर्ट"), ("settings", "Setup", "सेटअप"),
]
HEADERS = [("Admission number", "प्रवेश संख्या", False), ("Name", "नाम", False), ("Class", "कक्षा", False),
           ("Owed by today", "आज तक बकाया", True), ("Still to pay for the year", "इस वर्ष के लिए अभी बाकी", True),
           ("Paid this year", "इस वर्ष भुगतान किया", True)]
ROWS = [("ARTS-00007", "निखिल शेख", "बी.ए. प्रथम वर्ष – A", "10750", "26500", "5000"),
        ("ARTS-00013", "आरव रेड्डी", "बी.ए. प्रथम वर्ष – B", "12750", "125000", "-500"),
        ("ARTS-00101", "श्रृंखला त्रिपाठी", "बी.कॉम. द्वितीय वर्ष – C", "0", "1234567.5", "0")]
SHAPING = "क्षेत्र · त्रैमासिक · श्रृंखला · द्वितीय · प्रविष्टि · अंग्रेज़ी · ज्ञान · स्त्री · उत्कृष्ट · हृदय · र्‍य"


class TypeSampleView(LoginRequiredMixin, View):
    """English and Hindi side by side in the real page frame: headings, body, menu, a table with money."""

    def get(self, request):
        if not settings.DEBUG:
            raise Http404
        return render(request, "dev/type_sample.html", {
            "menu": MENU, "headers": HEADERS, "rows": ROWS, "shaping": SHAPING})
