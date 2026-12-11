"""Turn titles into URL slugs."""
import re


def slugify(text):
    """Lower-case slug: letters and digits, words joined by one hyphen."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    return "-".join(words)
