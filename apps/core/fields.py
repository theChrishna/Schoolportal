"""
Form fields that follow docs/ui-guidelines.md.

- DateDMYField: a plain text box for dates written DD-MM-YYYY (also 05/08/2007 or just 05082007).
  The browser's own date picker is not used, because it may show MM/DD/YYYY.
  static/js/inputs.js adds the hyphens while the person types (`data-format="date"`).
- PhoneInput: a box for a 10-digit mobile number; inputs.js keeps only the digits (`data-format="phone"`).
- use_plain_error_messages(): replaces Django's default form messages with plain
  ones that say how to fix the problem. Called once at start-up (CoreConfig.ready).
"""

import re

from django import forms
from django.utils.translation import gettext_lazy as _

DATE_INPUT_FORMATS = ["%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d"]


class DateDMYInput(forms.DateInput):
    input_type = "text"

    def __init__(self, attrs=None):
        base = {"placeholder": "DD-MM-YYYY", "inputmode": "numeric", "autocomplete": "off", "maxlength": "10",
                "data-format": "date"}
        super().__init__(attrs={**base, **(attrs or {})}, format="%d-%m-%Y")


class DateDMYField(forms.DateField):
    widget = DateDMYInput
    input_formats = DATE_INPUT_FORMATS
    default_error_messages = {
        "invalid": _("Write the date as DD-MM-YYYY, for example 05-08-2007."),
    }

    def to_python(self, value):
        # 05082007 is what people type; static/js/inputs.js adds the hyphens, and this keeps it working without the script.
        # Exactly 8 digits only: shorter runs of digits are ambiguous (3102207 could be 3-10-2207).
        if isinstance(value, str) and re.fullmatch(r"\d{8}", value.strip()):
            value = value.strip()
            value = f"{value[:2]}-{value[2:4]}-{value[4:]}"
        return super().to_python(value)

    def __init__(self, **kwargs):
        kwargs.setdefault("help_text", _("Type the digits, for example 05082007. The hyphens are added for you."))
        super().__init__(**kwargs)


class PhoneInput(forms.TextInput):
    """A mobile number: digits only, 10 of them (inputs.js). The server checks it again (students.services.normalize_phone)."""

    input_type = "tel"

    def __init__(self, attrs=None):
        super().__init__(attrs={"inputmode": "numeric", "autocomplete": "off", "data-format": "phone", **(attrs or {})})


def use_plain_error_messages():
    forms.Field.default_error_messages["required"] = _("Please fill this in.")
    forms.ChoiceField.default_error_messages["invalid_choice"] = _("Please choose one of the options in the list.")
    forms.ModelChoiceField.default_error_messages["invalid_choice"] = _("Please choose one of the options in the list.")
    forms.EmailField.default_error_messages["invalid"] = _("Write a full email address, for example name@example.com.")
    forms.DateField.default_error_messages["invalid"] = _("Write the date as DD-MM-YYYY, for example 05-08-2007.")
    forms.FileField.default_error_messages["required"] = _("Please choose a file.")
    forms.FileField.default_error_messages["empty"] = _("The chosen file is empty. Choose another file.")
    forms.FileField.default_error_messages["invalid"] = _("No file was received. Please choose the file again.")
    forms.CharField.default_error_messages["max_length"] = _("This is too long. Please shorten it.")
