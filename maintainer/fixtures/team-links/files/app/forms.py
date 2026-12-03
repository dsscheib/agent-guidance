"""Form-body parser for application/x-www-form-urlencoded submissions."""


def parse_form_body(raw_body):
    """Parse raw application/x-www-form-urlencoded text into a dict of string values."""
    result = {}
    for pair in (raw_body or "").split("&"):
        if "=" in pair:
            key, val = pair.split("=", 1)
            result[key] = val
    return result
