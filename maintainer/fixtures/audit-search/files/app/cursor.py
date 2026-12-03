"""Opaque pagination cursor helpers."""
import base64
import json


def encode_cursor(created_at):
    raw = json.dumps({"created_at": created_at}).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_cursor(token):
    data = json.loads(base64.urlsafe_b64decode(token.encode("ascii")).decode("utf-8"))
    return data["created_at"]
