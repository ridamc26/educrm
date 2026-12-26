"""Static files, read once and served with exact types and strict browser rules."""
from __future__ import annotations

import hashlib
from pathlib import Path

from starlette.requests import Request
from starlette.responses import Response

from ..config import ROOT

# Set by hand: Windows sometimes reports .js as plain text, and browsers then refuse it.
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".svg": "image/svg+xml", ".woff2": "font/woff2", ".png": "image/png", ".webp": "image/webp", ".jpg": "image/jpeg", ".txt": "text/plain; charset=utf-8"}

COMMON = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
# No outside scripts, styles, fonts or connections, no framing, and no way to turn text into code.
OFFICE_RULES = {
    **COMMON,
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; connect-src 'self'; media-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'; require-trusted-types-for 'script'; trusted-types 'none'"),
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(self), microphone=(self), geolocation=(), usb=(), serial=(), display-capture=()",
}
PUBLIC_RULES = {
    **COMMON,
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; connect-src 'self'; media-src 'self'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"),
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(self), microphone=(self), geolocation=()",
}


class Assets:
    def __init__(self, folders: list[str], rules: dict):
        self.rules, self.files = rules, {}
        for folder in folders:
            base = ROOT / "web" / folder
            for path in sorted(base.rglob("*")):
                if path.is_file() and path.suffix in TYPES:
                    self.files["/" + path.relative_to(base).as_posix()] = path

    def reply(self, request: Request, name: str) -> Response:
        path: Path | None = self.files.get(name)
        if not path:
            return Response("Not found", 404, self.rules, "text/plain")
        body = path.read_bytes()
        tag = f'"{hashlib.sha256(body).hexdigest()[:16]}"'
        headers = {**self.rules, "ETag": tag, "Cache-Control": "no-cache"}
        if request.headers.get("if-none-match") == tag:
            return Response(status_code=304, headers=headers)
        return Response(body, 200, headers, TYPES[path.suffix])
