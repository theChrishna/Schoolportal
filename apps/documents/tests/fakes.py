from urllib.parse import urlencode

from django.core.files.storage import InMemoryStorage


class FakeLinkStorage(InMemoryStorage):
    """Stands in for S3 link signing in tests: returns a recognisable URL with the expiry."""

    def url(self, name, parameters=None, expire=None):
        query = urlencode({"expires": expire, **(parameters or {})})
        return f"https://storage.test/{name}?{query}"
