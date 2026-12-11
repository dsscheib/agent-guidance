"""In-memory link store and URL validation."""


class LinkValidationError(ValueError):
    """Raised when a submitted link title or URL is invalid or unsafe."""


def validate_link(title, url):
    clean_title = (title or "").strip()
    clean_url = (url or "").strip()
    if not clean_title:
        raise LinkValidationError("title is required")
    if not clean_url:
        raise LinkValidationError("url is required")
    return clean_title, clean_url


class LinkStore:
    def __init__(self):
        self._items = []

    def add(self, title, url):
        clean_title, clean_url = validate_link(title, url)
        entry = {"title": clean_title, "url": clean_url}
        self._items.append(entry)
        return entry

    def list_links(self):
        return list(self._items)
