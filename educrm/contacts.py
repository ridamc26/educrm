"""Phone numbers and email addresses: tidy them and mask them. Finding them in text is in spotting.py."""
from __future__ import annotations

import re
import unicodedata

DOT = "\u2022"
# Real Indian mobile numbers start with 6, 7, 8 or 9. Synthetic students use
# +91 55555 xxxxx, which no operator can route, so demo data can never reach a
# real person.
SYNTHETIC_PREFIX = "+9155555"

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")


def normalise_phone(raw: str) -> str | None:
    """Return +91XXXXXXXXXX (or another full international number), or None."""
    raw = "".join(str(unicodedata.digit(c, c)) for c in raw or "").strip()  # any script's digits
    digits = re.sub(r"\D", "", raw)
    international = raw.startswith("+") or raw.startswith("00")
    if raw.startswith("00"):
        digits = digits[2:]
    if len(digits) == 12 and digits.startswith("91") and _is_mobile(digits[2:]):
        return "+" + digits
    if len(digits) == 11 and digits.startswith("0") and _is_mobile(digits[1:]):
        return "+91" + digits[1:]
    if len(digits) == 10 and _is_mobile(digits):
        return "+91" + digits
    if international and 8 <= len(digits) <= 15 and not digits.startswith("91"):
        return "+" + digits
    return None


def _is_mobile(ten: str) -> bool:
    return ten[0] in "6789" or ten.startswith("55555")


def normalise_email(raw: str) -> str | None:
    raw = (raw or "").strip().lower()
    return raw if _EMAIL.fullmatch(raw) else None


def is_synthetic(value: str) -> bool:
    return value.startswith((SYNTHETIC_PREFIX, "IN.demo")) or value.endswith(".example")


def mask(kind: str, value: str) -> dict:
    """What a browser is allowed to know. Never the whole value."""
    if kind == "whatsapp":  # a WhatsApp user who chose to hide their number
        return {"kind": "whatsapp", "first": "", "last": "", "hidden": 8}
    if kind == "phone":
        local = value[3:] if value.startswith("+91") else value.lstrip("+")
        return {"kind": "phone", "first": local[:2], "last": local[-2:], "hidden": max(len(local) - 4, 4)}
    name, _, domain = value.partition("@")
    return {"kind": "email", "first": name[:1], "last": "@" + domain, "hidden": max(len(name) - 1, 4)}


def mask_text(kind: str, value: str) -> str:
    m = mask(kind, value)
    return f"{m['first']}{DOT * 6}{m['last']}"
