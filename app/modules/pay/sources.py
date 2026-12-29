"""Resolve the local statutory pack outside pure rules, once per assessment."""
import hashlib
import json
from pathlib import Path

from app.rules import pay

REGISTRY = Path("data/sources/registry.json")
_DIGESTS = {
    "GG52232-R5970": "629567659ae05858657649190115ab536a2bd561340f54bef4d74dfefefab2e1",
    "GG54544-7384": "1b75eee97e920faf3f835741b19fc4f6e3bf4855a9616a9e9e5cbaa1088fd24e",
}


def verified_sources():
    try:
        rows = json.loads(REGISTRY.read_text(encoding="utf-8"))["entries"]
        acts = [r for r in rows if r.get("file") == "BCEA-75-1997.pdf"]
        if (len(acts) != 1 or acts[0]["status"] != "technically-checked (not legally reviewed)"
                or acts[0]["sha256"] != "2c3ed41edb6833d4ab1faf31f8f182cb3081488ca4fdfb1480c121f8df29db9e"):
            return set()
        verified = set()
        for source, (start, amount) in pay.DETERMINATIONS.items():
            matches = [r for r in rows if r.get("source_id") == source]
            if len(matches) != 1:
                continue
            row = matches[0]
            if (row.get("status") == "verified" and row.get("sha256") == _DIGESTS[source]
                    and row.get("effective_from") == str(start) and row.get("amount") == str(amount)):
                verified.add(source)
        return verified
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return set()


def working_time_findings(facts):
    sources = verified_sources()
    return [pay.ordinary_hours_screen(facts, verified_sources=sources),
            pay.earnings_threshold_flag(facts, verified_sources=sources)]

_WAGE_PACK = {
    pay.NMW_ACT: ("NMW-Act-9-2018.pdf", "cec294beadbae4cc18710b04615f47d0ef5ec5841c4220b5b1e3c722cfdbd2e7"),
    pay.NMW_NOTICE: ("NMW-Amendment-2026-Gazette-54075.pdf",
                     "c6a205ec4fb70fc1fbdb4b5ecc218895fad671ecf78d88a1ffcb0a5f1f51a557"),
}


def _wage_sources():
    """Both local originals and their unique registry entries must match the checked pack."""
    try:
        rows = json.loads(REGISTRY.read_text(encoding="utf-8"))["entries"]
        for source, (filename, digest) in _WAGE_PACK.items():
            row, = [r for r in rows if r.get("source_id") == source or r.get("file") == filename]
            if (row.get("source_id") != source or row.get("file") != filename
                    or row.get("status") != "technically-checked (not legally reviewed)"
                    or row.get("sha256") != digest
                    or hashlib.sha256((REGISTRY.parent / filename).read_bytes()).hexdigest() != digest):
                return set()
            if source == pay.NMW_NOTICE and (
                    row.get("effective_from") != str(pay.NMW_FROM)
                    or row.get("checked_through") != str(pay.NMW_CHECKED_THROUGH)):
                return set()
        return set(_WAGE_PACK)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return set()


def wage_finding(facts):
    return pay.nmw_screen(facts, verified_sources=_wage_sources())
