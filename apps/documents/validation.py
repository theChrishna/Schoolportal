"""
Upload checks: the real file content decides the type, not the name or the browser.

Allowed: PDF, JPEG, PNG. Size limit: DOCUMENT_MAX_BYTES. Images: longer side at most
DOCUMENT_MAX_IMAGE_SIDE pixels. Virus scanning and metadata stripping are in LOCK-LATER.
"""

import hashlib
import io
import os
from dataclasses import dataclass

from django.conf import settings
from django.utils.translation import gettext as _
from PIL import Image

KINDS = {
    # kind: (content type, allowed extensions, leading bytes)
    "pdf": ("application/pdf", {".pdf"}, b"%PDF-"),
    "jpg": ("image/jpeg", {".jpg", ".jpeg"}, b"\xff\xd8\xff"),
    "png": ("image/png", {".png"}, b"\x89PNG\r\n\x1a\n"),
}
PIL_FORMATS = {"jpg": "JPEG", "png": "PNG"}


class FileRejected(Exception):
    pass


@dataclass
class CheckedFile:
    data: bytes
    kind: str  # pdf, jpg, png (also the stored extension)
    content_type: str
    size: int
    sha256: str
    original_name: str


def _mb(n):
    return f"{n / (1024 * 1024):.0f} MB"


def check_file(name, data):
    """Return a CheckedFile or raise FileRejected with a message for the user."""
    max_bytes = settings.DOCUMENT_MAX_BYTES
    if not data:
        raise FileRejected(_("The file is empty. Scan or save the document again."))
    if len(data) > max_bytes:
        raise FileRejected(_("The file is %(size).1f MB, but the limit is %(limit)s. Scan it at a lower quality or split it.") % {"size": len(data) / (1024 * 1024), "limit": _mb(max_bytes)})

    kind = next((k for k, (_ct, _ext, magic) in KINDS.items() if data.startswith(magic)), None)
    if kind is None:
        raise FileRejected(_("Only PDF, JPG and PNG files can be added. This file is something else."))

    content_type, extensions, _magic = KINDS[kind]
    ext = os.path.splitext(name or "")[1].lower()
    if ext not in extensions:
        raise FileRejected(
            _("The file is really a %(kind)s, but its name ends in '%(ext)s'. Rename it or choose the right file.") % {"kind": kind.upper(), "ext": ext or "-"}
        )

    if kind == "pdf":
        if b"%%EOF" not in data[-2048:]:
            raise FileRejected(_("The PDF looks incomplete or damaged. Save or scan it again."))
    else:
        _check_image(data, kind)

    return CheckedFile(
        data=data,
        kind=kind,
        content_type=content_type,
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        original_name=os.path.basename(name or "")[:150],
    )


def _check_image(data, kind):
    max_side = settings.DOCUMENT_MAX_IMAGE_SIDE
    try:
        with Image.open(io.BytesIO(data)) as img:  # reads the header only
            if img.format != PIL_FORMATS[kind]:
                raise FileRejected(_("The picture is damaged, or is not really a JPG or PNG. Scan or save it again."))
            width, height = img.size
            if max(width, height) > max_side:
                raise FileRejected(
                    _("The picture is %(width)s × %(height)s pixels, but the limit is %(max)s pixels on the longer side. Scan it at a lower quality.") % {"width": width, "height": height, "max": max_side}
                )
        with Image.open(io.BytesIO(data)) as img:
            img.verify()  # structure check without fully decoding
    except FileRejected:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise FileRejected(_("The picture is far too large. Scan it at a lower quality."))
    except Exception:
        raise FileRejected(_("The picture is damaged, or is not really a JPG or PNG. Scan or save it again."))


def read_upload(uploaded):
    """Read an uploaded file, stopping just past the size limit."""
    data = uploaded.read(settings.DOCUMENT_MAX_BYTES + 1)
    return check_file(uploaded.name, data)
