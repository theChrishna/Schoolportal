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
        raise FileRejected("The file is empty.")
    if len(data) > max_bytes:
        raise FileRejected(f"The file is {len(data) / (1024 * 1024):.1f} MB; the limit is {_mb(max_bytes)}.")

    kind = next((k for k, (_, _, magic) in KINDS.items() if data.startswith(magic)), None)
    if kind is None:
        raise FileRejected("Only PDF, JPG and PNG files are allowed. This file is something else.")

    content_type, extensions, _ = KINDS[kind]
    ext = os.path.splitext(name or "")[1].lower()
    if ext not in extensions:
        raise FileRejected(
            f"The file content is {kind.upper()}, but its name ends in '{ext or 'nothing'}'. "
            "Rename it or choose the right file."
        )

    if kind == "pdf":
        if b"%%EOF" not in data[-2048:]:
            raise FileRejected("The PDF looks incomplete or damaged. Save or scan it again.")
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
                raise FileRejected("The image is damaged or not a real JPG/PNG.")
            width, height = img.size
            if max(width, height) > max_side:
                raise FileRejected(
                    f"The image is {width} × {height} pixels; the limit is {max_side} pixels on the longer side. "
                    "Resize it or scan at a lower resolution."
                )
        with Image.open(io.BytesIO(data)) as img:
            img.verify()  # structure check without fully decoding
    except FileRejected:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise FileRejected("The image is far too large.")
    except Exception:
        raise FileRejected("The image is damaged or not a real JPG/PNG.")


def read_upload(uploaded):
    """Read an uploaded file, stopping just past the size limit."""
    data = uploaded.read(settings.DOCUMENT_MAX_BYTES + 1)
    return check_file(uploaded.name, data)
