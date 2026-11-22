"""The standard document types from docs/students-documents.md. Institutes can change them afterwards."""

STANDARD_TYPES = [
    {"code": "PHOTO", "name": "Photo", "category": "admission", "is_required": True},
    {"code": "BIRTH", "name": "Birth certificate", "category": "identity", "is_required": True},
    {"code": "IDPROOF", "name": "ID proof", "category": "identity", "is_required": True,
     "guidance": "If this is an Aadhaar card, upload a masked copy only (first 8 digits hidden)."},
    {"code": "ADDRESS", "name": "Address proof", "category": "identity", "is_required": True},
    {"code": "MARKS", "name": "Previous marksheet", "category": "academic", "is_required": True},
    {"code": "TC", "name": "Transfer certificate", "category": "academic", "is_required": True},
    {"code": "INCOME", "name": "Income certificate", "category": "scholarships"},
    {"code": "SCHAPP", "name": "Scholarship application", "category": "scholarships"},
    {"code": "UNDERTAKING", "name": "Signed undertaking", "category": "scholarships", "allow_multiple": True,
     "guidance": "Signed by the guardian when the scholarship is given."},
    {"code": "FEERCPT", "name": "Fee receipt", "category": "fees", "allow_multiple": True},
    {"code": "LETTER", "name": "Letter", "category": "other", "allow_multiple": True},
]
