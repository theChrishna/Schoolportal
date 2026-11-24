"""
Static file addresses that change when the file changes, so office browsers load new styles and scripts at once
instead of mixing an old cached copy with new pages:  site.css?v=3f2a9c1b0d

In templates: {% load assets %}<link rel="stylesheet" href="{% fresh_static 'css/site.css' %}">
The version is the start of a hash of the file's content (read again whenever the file's time changes).
Hashed file names (ManifestStaticFilesStorage) remain a later step (docs/LOCK-LATER.md).
"""

import hashlib
import os

from django.contrib.staticfiles import finders
from django.templatetags.static import static

_cache = {}


def file_version(path):
    """A short hash of the file at this filesystem path ("" if it is missing)."""
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:
        return ""
    key = (path, mtime)
    if key not in _cache:
        with open(path, "rb") as f:
            _cache[key] = hashlib.sha256(f.read()).hexdigest()[:10]
    return _cache[key]


def fresh_static(name):
    """The static URL of `name` with ?v=<content hash>, or the plain URL if the file is not found."""
    url = static(name)
    path = finders.find(name)
    version = file_version(path) if path else ""
    return f"{url}?v={version}" if version else url
