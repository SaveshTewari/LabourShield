"""Loopback host allowlist and token helper primitives (lead-owned).

Single-user synthetic-data-only local prototype: ``host_ok`` is enforced by
middleware in ``app/main.py``. ``new_token``, ``token_hash`` and
``tokens_equal`` are helper primitives and are not wired as active server-wide
session or CSRF middleware (see ``docs/SECURITY_SUMMARY.md``). No CORS
wildcard, no external assets.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets

ALLOWED_HOSTS = {"127.0.0.1", "localhost", "127.0.0.1:8765", "localhost:8765"}
# "testserver" is Starlette TestClient's synthetic host (never routable, and
# browsers cannot forge a Host header) — allowed so tests exercise real routes.
ALLOWED_HOST_NAMES = {"127.0.0.1", "localhost", "testserver"}


import re as _re

_HOST_RE = _re.compile(r"^(localhost|127\.0\.0\.1|testserver)(:[0-9]{1,5})?$")


def host_ok(host_header: str | None, port_hint: int | None = None) -> bool:
    """Strict allowlist (Phase 3 fix for the previously-xfailed defect):
    only loopback names with an optional numeric port. Anything else —
    '@evil.com' suffixes, non-numeric/empty ports, trailing junk — fails."""
    if not host_header or not isinstance(host_header, str):
        return False
    h = host_header.strip().lower()
    if not _HOST_RE.match(h):
        return False
    name = h.rsplit(":", 1)[0] if ":" in h and not h.endswith(":") else h
    # rsplit trick above is safe now: regex already constrained the shape.
    return name in ALLOWED_HOST_NAMES


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def tokens_equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a or "", b or "")
