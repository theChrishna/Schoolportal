"""
Private file storage for documents. The only module that talks to storage.

- Files are stored under random keys: docs/<institute id>/<uuid>.<pdf|jpg|png>
- Opening a file = a signed link valid for DOCUMENT_LINK_SECONDS.
"""

import uuid

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import storages


def _store():
    return storages["documents"]


def new_key(institute_id, kind, prefix="docs"):
    return f"{prefix}/{institute_id}/{uuid.uuid4().hex}.{kind}"


def put(key, data, content_type, download_name):
    """Store bytes under `key`. The download name is kept as file metadata (never in the path)."""
    storage = _store()
    if hasattr(storage, "bucket"):  # S3: write directly so the served headers are set on the file
        storage.bucket.put_object(
            Key=key,
            Body=data,
            ContentType=content_type,
            ContentDisposition=_disposition(download_name),
        )
        return key
    saved = storage.save(key, ContentFile(data))  # other storages (tests)
    if saved != key:
        raise RuntimeError("Storage changed the file key; refusing to continue.")
    return key


def read(key):
    with _store().open(key, "rb") as f:
        return f.read()


def delete(key):
    _store().delete(key)


def signed_link(key, content_type, download_name):
    """A link to the file that stops working after DOCUMENT_LINK_SECONDS."""
    return storages["documents_links"].url(
        key,
        parameters={
            "ResponseContentType": content_type,
            "ResponseContentDisposition": _disposition(download_name),
            "ResponseCacheControl": "no-store",
        },
        expire=settings.DOCUMENT_LINK_SECONDS,
    )


def _disposition(download_name):
    safe = "".join(c if c.isalnum() or c in "-_." else "-" for c in download_name)[:120]
    return f'inline; filename="{safe}"'


def ensure_bucket():
    """Create the private bucket if it does not exist (S3 storage only). Returns a message."""
    storage = _store()
    if not hasattr(storage, "connection"):
        return "Not S3 storage; nothing to do."
    client = storage.connection.meta.client
    bucket = storage.bucket_name
    existing = {b["Name"] for b in client.list_buckets().get("Buckets", [])}
    if bucket in existing:
        return f"Bucket '{bucket}' already exists."
    client.create_bucket(Bucket=bucket)
    return f"Created private bucket '{bucket}'."
