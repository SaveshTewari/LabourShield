"""Tamper-evident (within local threat model) prospective audit hash chain.

Each event hashes prev_hash + canonical fields (static ``local-app`` actor,
UTC timestamp, action, subject_id; no record contents or verified identity).
Prospective from Milestone 2 onward with no historical backfill. A local admin
CAN rewrite history or truncate a valid prefix undetected — verification only
makes silent edits to retained rows detectable, or prefix truncation detectable
to a later verifier holding a separately stored trusted head hash. Documented
limitation, not proof of anything.
"""
from __future__ import annotations

import hashlib
import json


def event_hash(prev_hash: str | None, actor: str, action: str, subject_id: str | None, created_at: str) -> str:
    payload = json.dumps(
        {"prev": prev_hash or "", "actor": actor, "action": action,
         "subject_id": subject_id or "", "ts": created_at},
        sort_keys=True, separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def verify_chain(events: list[dict]) -> bool:
    """events: rows with actor/action/subject_id/created_at/prev_hash/hash, in order."""
    prev = None
    for e in events:
        if e.get("prev_hash") != prev:
            return False
        if event_hash(prev, e["actor"], e["action"], e.get("subject_id"), e["created_at"]) != e.get("hash"):
            return False
        prev = e["hash"]
    return True
