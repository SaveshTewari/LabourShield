"""Professional workspace (Phase 2, lead): sidebar pages wired to the Phase 1
engines and the encrypted SQLite store. Demo vault is a separate DB file,
auto-unlocked in memory with a labelled demo password; the personal vault stays
locked until the user unlocks it in Settings. No new legal rules."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
import uuid
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response
from starlette.datastructures import UploadFile

from app.core.store import Store
from app.core.pdfexport import PdfPageLimitError, html_to_pdf_text, text_to_pdf
from app.modules.pay.sources import wage_finding, working_time_findings
from app.rules import pay as pay_rules, dismissal as dismissal_rules, ccma_dates
from app.modules.ingest.extract import extract as ingest_extract
from app.modules.contracts.audit import audit_contract, classify_clauses
from app.modules.incidents.incidents import assess_incident
from app.modules.challenge.challenge import challenge as challenge_case
from app.ui import case_facts
from app.modules.grievances.grievances import GrievancePrivacyError, check_grievance_input
from app.vault.crypto import VaultError
from app.modules.documents.studio import render_draft, TEMPLATES
from app.modules.bundles.bundles import build_bundle
from app.modules.dashboard.metrics import build_dashboard_summary
from app.vault.vault import Vault
from app.ui.theme import (
    esc,
    get_theme,
    get_theme_next,
    layout,
    reset_theme_context,
    safe_local_redirect,
    set_theme_context,
)

router = APIRouter(tags=["professional-workspace"])
DEMO_PW = "demo-labourshield"
_vaults: dict = {}
_stores: dict = {}


def _paths(mode: str) -> str:
    if mode == "demo":
        return os.environ.get("LS_DEMO_DB", "data/demo.db")
    return os.environ.get("LS_DB", "data/labourshield.db")


def _store(mode: str) -> Store:
    p = _paths(mode)
    if p not in _stores:
        _stores[p] = Store(p)
    return _stores[p]


def _vault(mode: str) -> Vault:
    p = _paths(mode)
    if p not in _vaults:
        _vaults[p] = Vault(db_path=p)
    return _vaults[p]


def _ok(v) -> bool:
    """Vault.is_unlocked is a property on Agent 11's Vault."""
    u = v.is_unlocked
    return bool(u() if callable(u) else u)


def _ensure(mode: str):
    v = _vault(mode)
    if mode == "demo" and not _ok(v):
        try:
            v.unlock(DEMO_PW)
        except VaultError:
            pass
    return v


def _sast_today() -> date:
    return datetime.now(timezone(timedelta(hours=2))).date()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _mode(req: Request) -> str:
    return "demo" if req.query_params.get("demo") == "1" or "demo=1" in req.headers.get("referer", "") else "real"


def _demo_q(mode: str) -> str:
    return "?demo=1" if mode == "demo" else ""


async def _form(request: Request, *, unique=False) -> dict:
    body = (await request.body()).decode("utf-8", "replace")
    out = {}
    for k, v in parse_qsl(body, keep_blank_values=True):
        if unique and k in out:
            raise ValueError("Repeated field. Submit each answer only once.")
        out.setdefault(k, v)
    return out


def _origin_ok(req: Request) -> bool:
    origin = req.headers.get("origin") or req.headers.get("referer") or ""
    return (not origin) or ("127.0.0.1" in origin) or ("localhost" in origin)


_ACTIVE_GET_ROUTES = {
    "overview": "/app",
    "cases": "/app/cases",
    "pay": "/app/pay",
    "contracts": "/app/contracts",
    "discipline": "/app/dismissal",
    "grievances": "/app/grievances",
    "ccma": "/app/ccma",
    "challenge": "/app/challenge",
    "documents": "/app/documents",
    "reports": "/app/reports",
    "sources": "/app/sources",
    "settings": "/app/settings",
}

_CASE_POST_SUFFIXES = (
    "/assess",
    "/correct",
    "/close",
    "/evidence",
    "/document",
    "/bundle",
    "/tasks/add",
)


def _safe_theme_next(active: str, mode: str, fallback: str | None = None) -> str:
    q = _demo_q(mode)
    default = fallback if fallback is not None else f"{_ACTIVE_GET_ROUTES.get(active, '/app')}{q}"
    raw = safe_local_redirect(get_theme_next(), fallback=default)
    parts = urlsplit(raw)
    path = parts.path.rstrip("/") or "/app"
    qs = f"?{parts.query}" if parts.query else q
    if path == "/app/contracts/save-reviews":
        return f"/app/contracts{q}"
    if path == "/app/documents/download":
        return f"/app/documents{q}"
    if path == "/app/reports/bundle":
        return f"/app/reports{q}"
    if path.startswith("/app/settings/"):
        return f"/app/settings{q}"
    if path.startswith("/app/cases/"):
        if fallback is not None:
            return fallback
        if path.endswith(_CASE_POST_SUFFIXES) or re.match(r"^/app/cases/[^/]+/tasks/[^/]+/toggle$", path):
            cid_seg = path[len("/app/cases/"):].split("/", 1)[0]
            return f"/app/cases/{cid_seg}{q}" if cid_seg and cid_seg != "new" else f"/app/cases{q}"
    return f"{path}{qs}" if path.startswith("/app") else default


def _demo_badge(mode: str) -> str:
    return '<span class="badge st-warn">DEMO</span>' if mode == "demo" else ""


def _page(title, content, active, mode, status=200, next_path=None):
    target = _safe_theme_next(active, mode, fallback=next_path)
    toks = set_theme_context(get_theme(), next_path=target)
    try:
        return HTMLResponse(layout(title, content, active, demo=(mode == "demo")), status_code=status)
    finally:
        reset_theme_context(toks)


def _err(title, msg, active, mode):
    q = _demo_q(mode)
    fallback = f"{_ACTIVE_GET_ROUTES.get(active, '/app')}{q}"
    return _page(
        title,
        f'<div class="docket-head"><div class="eyebrow">Evidence Docket</div><h1>{esc(title)}</h1></div>'
        f'<div class="err" role="alert">{esc(msg)}</div>'
        f'<div class="action-bar"><a class="btn ghost" href="/app/settings{q}">Go to Settings &amp; privacy</a>'
        f'<a class="btn ghost" href="{esc(fallback)}">Return to section</a></div>',
        active,
        mode,
        400,
        next_path=fallback,
    )


def _locked(mode, active, title):
    q = _demo_q(mode)
    fallback = f"{_ACTIVE_GET_ROUTES.get(active, '/app')}{q}"
    return _page(
        title,
        f'<div class="docket-head"><div class="eyebrow">Evidence Docket · Vault Locked</div><h1>{esc(title)}</h1></div>'
        f'<div class="notice"><strong>The vault is locked.</strong> '
        f'Unlock it in Settings &amp; privacy before working with case records. '
        f'Demonstration data is available without a personal password.</div>'
        f'<div class="action-bar"><a class="btn" href="/app/settings{q}">Unlock in Settings</a>'
        f'<a class="btn teal" href="/app?demo=1">Explore demo data</a></div>',
        active,
        mode,
        next_path=fallback,
    )


STATUS_LABELS = {"supported_finding": "Issue identified on supplied facts", "potential_concern": "Possible concern — review",
                 "no_issue_in_scope": "No issue identified in scope checked", "unknown": "Unknown — information missing",
                 "not_applicable": "Not applicable", "unavailable": "Unavailable — not verified yet",
                 "manual_review": "Professional review required"}

FACT_LABELS = {"complainant_ref": "Complainant reference", "respondent_ref": "Respondent reference",
               "employee_ref": "Employee reference", "employee_response": "Employee response",
               "policy_version": "Policy version", "allegation": "Allegation (as reported)",
               "category": "Category", "pay_amount": "Pay amount", "pay_basis": "Pay basis",
               "worker_category": "Worker category", "witnesses": "Witnesses", "evidence_links": "Evidence references"}


_RULE_LABELS = {
    "GRV-CONFLICT-UNKNOWN": "Conflict of interest not established",
    "GRV-CONFLICT-UNRESOLVED": "Conflict of interest unresolved",
    "GRV-RESPONSE-MISSING": "Response not recorded",
    "INCIDENT_EMPLOYEE_RESPONSE_RECORDED": "Employee response recorded",
    "ccma:rules_commencement": "CCMA Rules commencement (unverified)",
    "ccma:trigger_anchor": "Trigger date anchor",
    "ccma:referral_period": "Referral period (statutory)",
    "pay:earnings_threshold": "Earnings threshold applicability",
}


def human_rule(rule_id: str) -> str:
    """Readable check name; machine ID preserved in technical details."""
    rid = str(rule_id or "")
    if rid in _RULE_LABELS:
        return _RULE_LABELS[rid]
    words = rid.replace(":", " ").replace("_", " ").replace("-", " ").strip().lower()
    return words[:1].upper() + words[1:] if words else rid


_FINDING_CARD_CLASS = {
    "no_issue_in_scope": "finding-ok",
    "supported_finding": "finding-bad",
    "potential_concern": "finding-warn",
    "unknown": "finding-warn",
    "manual_review": "finding-copper",
    "unavailable": "finding-mut",
    "not_applicable": "finding-mut",
}

_FINDING_BADGE_CLASS = {
    "no_issue_in_scope": "st-ok",
    "supported_finding": "st-bad",
    "potential_concern": "st-warn",
    "unknown": "st-warn",
    "manual_review": "st-copper",
    "unavailable": "st-mut",
    "not_applicable": "st-mut",
}

_FINDING_CATEGORY_LABEL = {
    "manual_review": "Human Review Required",
    "unavailable": "Unsupported Coverage",
    "unknown": "Unknown / Missing",
    "potential_concern": "Potential Concern",
    "supported_finding": "Supported Finding",
    "no_issue_in_scope": "Completed / In-Scope Check",
    "not_applicable": "Not Applicable",
}


def _findings_html(findings) -> str:
    if not findings:
        return '<div class="card"><p>No findings yet. Run an assessment to populate this section.</p></div>'
    rows = []
    for f in findings:
        status = f.get("status")
        rule_id = f.get("rule_id")
        rule_ver = f.get("rule_version") or ""
        refs = "; ".join(
            f"{r.get('source_id','')} {r.get('section','')} ({r.get('locator','')})"
            for r in (f.get("source_refs") or [])
        )
        missing = ", ".join(f.get("missing") or []) or "—"
        conflicts = "; ".join(f.get("conflicts") or []) or "—"
        card_cls = _FINDING_CARD_CLASS.get(status, "finding-mut")
        badge_cls = _FINDING_BADGE_CLASS.get(status, "st-mut")
        cat_label = _FINDING_CATEGORY_LABEL.get(status, "Review Item")
        st_label = STATUS_LABELS.get(status, status)
        rem_html = (
            f'<p class="finding-rem"><strong>Next step:</strong> {esc(f.get("remediation"))}</p>'
            if f.get("remediation") else ""
        )
        ver_html = f'<dt>Rule version</dt><dd class="mono num">{esc(rule_ver)}</dd>' if rule_ver else ""
        rows.append(
            f'<tr class="finding-card {card_cls}">'
            f'<td class="finding-head">'
            f'<div class="finding-title">'
            f'<span class="kicker">{esc(cat_label)}</span>'
            f'<strong>{esc(human_rule(rule_id))}</strong>'
            f'</div>'
            f'<span class="badge {badge_cls}">{esc(st_label)}</span><br>'
            f'<code class="hint">{esc(rule_id)}</code></td>'
            f'<td>{esc(f.get("explanation_plain"))}'
            f'{rem_html}'
            f'<details class="finding-trace"><summary>Inputs, sources &amp; trace</summary>'
            f'<dl class="dl-list">'
            f'<dt>Rule ID</dt><dd><code class="mono">{esc(rule_id)}</code></dd>'
            f'<dt>Status code</dt><dd><code class="mono">{esc(status)}</code></dd>'
            f'{ver_html}'
            f'<dt>Sources</dt><dd>{esc(refs or "none recorded")}</dd>'
            f'<dt>Inputs</dt><dd class="mono num">{esc(json.dumps(f.get("inputs") or {}, default=str))}</dd>'
            f'<dt>Missing</dt><dd>{esc(missing)}</dd>'
            f'<dt>Conflicts</dt><dd>{esc(conflicts)}</dd>'
            f'</dl></details></td></tr>'
        )
    return f'<table class="findings-table"><tbody class="findings-list">{"".join(rows)}</tbody></table>'


# ------------------------------------------------------------------ cases

def _case_ctx(mode, cid):
    return f"case:{cid}:payload:v1"


def create_case(mode, title, kind, facts):
    return create_case_snapshot(mode, title, kind, facts)[0]


def create_case_snapshot(mode, title, kind, facts):
    """Keep the inserted row marker for a separately committed first assessment."""
    v = _ensure(mode); assert _ok(v)
    cid = Store.new_id()
    payload = {"title": title, "kind": kind, "status": "open", "facts": facts,
               "version": 1, "created": _now()}
    nonce, ct = v.encrypt_record(json.dumps(payload).encode(), _case_ctx(mode, cid))
    with _store(mode).transaction() as store:
        saved = store.execute(
            "INSERT INTO cases(id,org_id,kind,status,payload_enc,payload_nonce,created_at,updated_at,sensitive) VALUES(?,?,?,?,?,?,?,?,?)",
            (cid, mode, kind, "open", ct, nonce, _now(), _now(), 1 if kind == "grievance" else 0))
        if saved.rowcount != 1:
            raise sqlite3.IntegrityError("Case was not created")
        store.record_event("case.created", cid)
    return cid, nonce


def get_case(mode, cid):
    return _case_snapshot(mode, cid)[0]


def _case_snapshot(mode, cid):
    """Read the payload and the row marker for a conditional write together."""
    rows = _store(mode).query("SELECT payload_enc,payload_nonce FROM cases WHERE id=?", (cid,))
    if not rows:
        return None, None
    v = _ensure(mode)
    nonce = rows[0]["payload_nonce"]
    return json.loads(v.decrypt_record(nonce, rows[0]["payload_enc"], _case_ctx(mode, cid))), nonce


def list_cases(mode):
    rows = _store(mode).query("SELECT id,kind,status,created_at FROM cases ORDER BY created_at DESC")
    out = []
    for r in rows:
        try:
            p = get_case(mode, r["id"])
        except Exception:
            p = {"title": "(unreadable)", "facts": {}}
        out.append({"id": r["id"], "kind": r["kind"], "status": r["status"], "created": r["created_at"],
                    "title": p.get("title", ""), "status_payload": p.get("status", r["status"]),
                    "version": p.get("version", 1)})
    return out


class AssessmentConflict(ValueError):
    """The assessment no longer has its original case in this workspace."""


def save_findings(mode, cid, findings, case_nonce=None):
    v = _ensure(mode)
    nonce, ct = v.encrypt_record(json.dumps(findings).encode(), f"case:{cid}:findings:v1")
    fid = Store.new_id()
    with _store(mode).transaction(immediate=True) as store:
        # A competing writer may have committed while BEGIN IMMEDIATE waited.
        # Check the parent under the same writer lock as the bundle and event.
        parent = store.query("SELECT payload_nonce FROM cases WHERE id=? AND org_id=?", (cid, mode))
        if not parent or (case_nonce is not None and parent[0]["payload_nonce"] != case_nonce):
            raise AssessmentConflict("The case changed or is no longer available.")
        previous = store.query("SELECT 1 FROM findings WHERE case_id=? LIMIT 1", (cid,))
        saved = store.execute(
            "INSERT INTO findings(id,case_id,rule_id,rule_version,status,payload_enc,nonce,created_at) VALUES(?,?,?,?,?,?,?,?)",
            (fid, cid, "bundle", "ws/1", "recorded", ct, nonce, _now()))
        if saved.rowcount != 1:
            raise sqlite3.IntegrityError("Assessment was not saved")
        store.record_event("case.reassessed" if previous else "case.assessed", f"{cid}/{fid}")


def load_findings(mode, cid):
    """All assessment runs concatenated (legacy helper for tests)."""
    out = []
    for _ts, run in load_findings_history(mode, cid):
        out.extend(run)
    return out


def load_findings_history(mode, cid):
    """[(created_at_iso, findings)] oldest first — versions are preserved."""
    rows = _store(mode).query("SELECT payload_enc,nonce,created_at FROM findings WHERE case_id=? ORDER BY created_at, rowid", (cid,))
    v = _ensure(mode); out = []
    for r in rows:
        try:
            out.append((r["created_at"], json.loads(v.decrypt_record(r["nonce"], r["payload_enc"], f"case:{cid}:findings:v1"))))
        except Exception:
            pass
    return out


def load_latest_findings(mode, cid):
    hist = load_findings_history(mode, cid)
    return hist[-1][1] if hist else []


def _challenge_evidence(facts):
    keys = ("statements", "employer_evidence", "employee_evidence")
    return {key: facts[key] for key in keys if key in facts}


def case_findings(payload):
    facts = case_facts.current_facts(payload)
    kind = payload.get("kind", "")
    if kind in ("pay", "contract", "incident"):
        facts = {k: v for k, v in facts.items() if v not in ("unknown", "na")}
    findings = []
    # A dismissal journey supplies a procedural checklist, not an incident narrative.
    guided_procedure = any(key in facts for key in (
        "opportunity", "notified", "independent_dm", "sanction_consideration",
        "dismissal_ground", "dismissal_date"))
    has_incident = any(facts.get(k) for k, *_ in KIND_FIELDS["incident"])
    if kind == "incident" or (kind in ("misconduct", "dismissal") and (not guided_procedure or has_incident)):
        case = {"allegation": facts.get("allegation") or facts.get("title") or payload.get("title"),
                "policy_version": facts.get("policy_version") or None,
                "witnesses": [w for w in (facts.get("witnesses") or "").split(",") if w.strip()],
                "evidence_links": [e for e in (facts.get("evidence_links") or "").split(",") if e.strip()],
                "employee_response": facts.get("employee_response") or None,
                "events": facts.get("events") or []}
        findings += assess_incident(case)
        findings += challenge_case({**case, **_challenge_evidence(facts), "alternative_explanations": facts.get("alternative_explanations")})
    if kind in ("misconduct", "dismissal", "grievance", "ccma"):
        findings += case_facts.material_findings(kind, facts)
    if kind == "pay":
        findings += [wage_finding(facts), *working_time_findings(facts)]
    if kind == "contract" and facts.get("contract_text"):
        ex = ingest_extract(facts["contract_text"].encode(), "text/plain")
        findings += audit_contract(ex, {"pay_module_results": None} if facts.get("pay_amount") else {})
    if not findings:
        findings += challenge_case(facts)
    return findings


def assess_case(mode, cid, payload=None):
    current, case_nonce = _case_snapshot(mode, cid)
    # Callers supplying a previously read case must also match this snapshot.
    if payload is not None and payload != current:
        raise AssessmentConflict("The case changed or is no longer available.")
    if current is None:
        return None
    findings = case_findings(current)
    save_findings(mode, cid, findings, case_nonce)
    return findings


DEMO_CASES = [
    ("Demo A — repeated lateness", "incident",
     {"allegation": "Repeated late arrivals in March 2026", "policy_version": "demo-policy-v1",
      "witnesses": "supervisor", "evidence_links": "roster-export", "employee_response": "",
      "events": [{"event_id": "e1", "title": "late arrival", "date": "2026-03-12"},
                 {"event_id": "e1", "title": "late arrival", "date": "2026-03-13"}]}),
    ("Demo B — pay across March 2026 change", "pay",
     {"pay_amount": "30.23", "pay_basis": "hourly", "worker_category": "standard",
      "assessment_date": "2026-03-01", "ordinary_hours_per_week": "45", "days_per_week": "5"}),
    ("Demo C — CCMA notice, disputed date", "ccma",
     {"forum_question": "unknown", "referral_type": "dismissal", "event_date": "2026-11-01",
      "disputed_trigger": "yes"}),
    ("Demo D — confidential grievance", "grievance",
     {"category": "harassment", "complainant_ref": "EMP-002", "respondent_ref": "EMP-003"}),
]


def seed_demo():
    """Create missing demo cases by title."""
    _ensure("demo")
    existing = {c["title"] for c in list_cases("demo")}
    for title, kind, facts in DEMO_CASES:
        if title in existing:
            continue
        cid = create_case("demo", title, kind, facts)
        assess_case("demo", cid)


def _case_select(mode, selected=""):
    """Case picker for standalone tools (only when vault unlocked)."""
    v = _ensure(mode)
    if not _ok(v):
        return '<p class="hint">Unlock the vault in Settings to attach results to a case.</p>'
    opts = "".join(f'<option value="{esc(c["id"])}"{" selected" if selected == c["id"] else ""}>{esc(c["title"])}</option>' for c in list_cases(mode))
    return (f'<label for="case_id">Save findings to case <span class="hint">(optional — standalone results are not saved)</span></label>'
            f'<select id="case_id" name="case_id"><option value="">No case — do not save</option>{opts}</select>')


def _maybe_attach(mode, case_id, findings):
    if not case_id:
        return ""
    v = _ensure(mode)
    if not _ok(v):
        return '<div class="notice">Findings were NOT saved. Unlock the vault and run the check again.</div>'
    payload, case_nonce = _case_snapshot(mode, case_id)
    if payload is None:
        return '<div class="notice">Findings were NOT saved. Check the case list and select an available case.</div>'
    try:
        save_findings(mode, case_id, findings, case_nonce)
    except AssessmentConflict:
        return ('<div class="notice" role="alert">Findings were NOT saved. The case changed or is no longer '
                'available. Review the case list and run the check again.</div>')
    q = _demo_q(mode)
    return (f'<div class="okbox" role="status">Findings saved to the case as a new assessment run '
            f'(previous runs preserved). <a href="/app/cases/{esc(case_id)}{q}">Open case</a></div>')


# ------------------------------------------------------------------ pages

def _display_run(payload, run):
    """Do not let a stale or unsupported date drive current actions. Never edit the snapshot."""
    dates = [f for f in run if f.get("inputs", {}).get("deadline_tentative")
             or f["rule_id"] == "ccma:tentative_date"
             or (f["rule_id"] == "ccma_workspace.deadline_display" and
                 f["inputs"].get("deadline") not in (None, "not_displayed"))]
    if not dates:
        return run
    facts = case_facts.current_facts(payload)
    try:
        display = case_facts.notice_review(facts)["deadline_display"]
        allowed = display["deadline"]
    except ValueError:
        allowed = None
    trace = next((f["inputs"] for f in run if f["rule_id"] == "ccma_workspace.deadline_display"), {})
    if (allowed and trace.get("disputed_trigger") == "false"
            and all(trace.get(k) == facts.get(k) for k in ("event_date", "service_date", "forum_question", "referral_type"))
            and all((f["inputs"].get("deadline_tentative") or f["inputs"].get("deadline")) == allowed
                    for f in dates)):
        return run
    return [dict(f, status="manual_review", inputs={}, remediation="Review the notice and reassess.",
                 explanation_plain="Calculated date withheld. The saved run cannot establish a date for the current facts.")
            if f in dates else f for f in run]


def render_overview(mode="real", demo=False):
    demo = demo or mode == "demo"
    m = "demo" if demo else "real"
    try:
        if not _ok(_ensure(m)):
            if m == "real":
                return _locked(m, "overview", "Professional dashboard").body.decode()
            raise VaultError("Demo vault unavailable")
        return _unlocked_overview(demo)
    except (VaultError, sqlite3.Error, OSError, ValueError):
        return layout("Professional dashboard", "<h1>Professional dashboard</h1>"
                      '<div class="err" role="alert">Vault data unavailable. Counts cannot be shown.</div>',
                      "overview", demo=demo)


def _unlocked_overview(demo):
    """Phase 3: every KPI derived from the selected vault's cases/findings.

    Demo mode uses the demo repository (seeded synthetic cases), never the
    disconnected hardcoded fixtures (those remain only in automated tests
    via app.ui.pro.render_dashboard). Denominator/uncertainty semantics are
    those of build_dashboard_summary.
    """
    from app.ui.pro import empty_dashboard_metrics
    from app.ui.theme import fmt_sast

    q = "?demo=1" if demo else ""
    m = "demo" if demo else "real"
    if demo:
        seed_demo()
    cases = list_cases(m)
    findings = []
    tasks = []
    corrections = []
    for c in cases:
        history = load_findings_history(m, c["id"])
        payload = get_case(m, c["id"])
        if payload is None:
            raise ValueError("Case unavailable")
        lf = _display_run(payload, history[-1][1]) if history else []
        findings += lf
        if history:
            before = payload.get("runs_before_first_correction")
            corrections.append({"corrected": before is not None and len(history) > before})
        for f in lf:
            dl = (f.get("inputs") or {}).get("deadline_tentative")
            if dl:
                tasks.append({"id": f"T-{c['id'][:6]}", "verified": False, "due_date": dl})
    open_tasks = []
    for c in cases:
        _p0 = get_case(m, c["id"]) or {}
        for t in ((_p0.get("facts") or {}).get("tasks") or []):
            if t.get("status") != "done":
                open_tasks.append((c["title"], t))
    if cases:
        m_cases = [{"id": c["id"], "status": c.get("status_payload") or c["status"],
                    "opened_date": (c.get("created") or "")[:10],
                    "closed_date": (payload.get("closed_date") if False else None)} for c in cases]
        # closed_date/created refinement from payloads:
        m_cases = []
        for c in cases:
            p = get_case(m, c["id"]) or {}
            m_cases.append({"id": c["id"], "status": p.get("status", c["status"]),
                            "opened_date": (p.get("created") or c.get("created") or "")[:10],
                            "closed_date": p.get("closed_date")})
        metrics = build_dashboard_summary(m_cases, findings, tasks,
                                          as_of=_sast_today(),
                                          correction_items=corrections)
    else:
        metrics = empty_dashboard_metrics()
    ev = metrics.get("evidence_completeness") or {}
    corr = metrics.get("correction_rate") or {}
    tsk = metrics.get("tasks_due") or {}
    ver = (tsk.get("verified") or {}).get("due", 0)
    ten = (tsk.get("tentative") or {}).get("due", 0)
    unver = (tsk.get("unknown") or {}).get("open_total", 0)
    evid_rate = "—" if ev.get("rate") is None else f"{ev['rate']:.1%}"
    corr_rate = "—" if corr.get("rate") is None else f"{corr['rate']:.1%}"
    denom0 = ' <span class="hint">(denominator 0 — no rate; not 0%)</span>' if ev.get("denominator", 0) == 0 else ""
    scope = "Demo workspace (isolated synthetic vault)" if demo else "Personal vault (synthetic data only)"
    extra = (f'<div class="demo-banner" role="status"><span class="badge st-warn">DEMO</span> '
             f'<span>Synthetic demonstration workspace — {len(cases)} case(s) in the isolated demo vault '
             f'(separate from the personal synthetic vault).</span></div>' if demo else "")
    empty_block = ""
    if metrics.get("cases_total", 0) == 0 and not demo:
        empty_block = (f'<div class="card panel-gap"><h2>Start here</h2><p>No open cases in scope (0 cases supplied). '
                       f'No cases exist yet in this vault.</p><div class="action-bar">'
                       f'<a class="btn" href="/app/cases{q}">Create a case</a>'
                       f'<a class="btn teal" href="/app?demo=1">Explore synthetic demonstration data</a></div></div>')

    def _bars(counter, link):
        mx = max(counter.values(), default=0) or 1
        return "".join(
            f'<div class="bar-row"><span><a href="{link}">{esc(k)}</a></span>'
            f'<span class="bar-track"><span class="bar" style="display:block;width:{round(100*n/mx)}%"></span></span><span class="num">{n}</span></div>'
            for k, n in sorted(counter.items())) or "<p>None recorded.</p>"

    from collections import Counter
    by_status = Counter((get_case(m, c["id"]) or {}).get("status", c["status"]) for c in cases)
    by_type = Counter(c["kind"] for c in cases)
    prio_items = [f for f in findings if f.get("status") in ("unknown", "manual_review", "potential_concern")][:8]
    prio = "".join(
        f'<li class="action-item"><div><span class="badge st-teal">Task</span> '
        f'<strong>{esc(t.get("title"))}</strong></div>'
        f'<span class="hint">{esc(ct)}</span></li>'
        for ct, t in open_tasks[:8]
    )
    prio += "".join(
        f'<li class="action-item"><div>'
        f'<span class="badge {_FINDING_BADGE_CLASS.get(f.get("status"), "st-mut")}">{esc(_FINDING_CATEGORY_LABEL.get(f.get("status"), f.get("status")))}</span> '
        f'<code class="mono">{esc(f.get("rule_id"))}</code></div>'
        f'<span>{esc((f.get("explanation_plain") or "")[:160])}</span></li>'
        for f in prio_items
    )
    recent_rows = "".join(
        f'<tr>'
        f'<td class="num-cell"><span class="case-id" style="margin-bottom:0">{esc(c["id"][:8])}</span></td>'
        f'<td><a href="/app/cases/{c["id"]}{q}">{esc(c["title"])}</a></td>'
        f'<td>{esc(KIND_LABELS.get(c["kind"], c["kind"]))}</td>'
        f'<td><span class="badge {"st-teal" if c["status"] == "open" else "st-mut"}">{esc(c["status"])}</span></td>'
        f'<td class="num-cell">{esc(fmt_sast(c["created"]))}</td>'
        f'</tr>'
        for c in cases[:8]
    )
    recent_block = (
        f'<div class="table-wrap"><table><thead><tr>'
        f'<th>Case ID</th><th>Title</th><th>Type</th><th>Status</th><th>Created (SAST)</th>'
        f'</tr></thead><tbody>{recent_rows}</tbody></table></div>'
        if recent_rows else '<p>No recent activity.</p>'
    )
    med = (metrics.get("median_admin_resolution_days") or {})
    med_txt = med.get("median_days") if med.get("median_days") is not None else "—"
    # Phase 4 defined counts over LATEST runs only (historical runs preserved separately).
    _fc = {}
    for _f in findings:
        _fc[_f.get("status")] = _fc.get(_f.get("status"), 0) + 1
    n_action = _fc.get("potential_concern", 0) + _fc.get("supported_finding", 0)
    n_review = _fc.get("manual_review", 0)
    n_unknown = _fc.get("unknown", 0)
    n_unavail = _fc.get("unavailable", 0)
    n_findings = len(findings)
    content = f"""<div class="docket-head">
<div class="eyebrow">Evidence Docket · Workspace Overview</div>
<h1>Professional dashboard</h1>
<p>Reporting scope: <strong>{esc(scope)}</strong>, derived live from the stored cases and latest
assessment run in this vault. Every rate is shown with its denominator. Unavailable results are shown
as unavailable — never 0%. Tentative deadlines are never merged with verified deadlines.</p>
<div class="action-bar"><a class="btn" href="/app/cases/new{q}">+ New case</a><a class="btn ghost" href="/app/cases{q}">Open case register</a></div>
</div>{extra}
<details><summary>How these numbers are calculated</summary>
<p>Active cases = cases not administratively closed. Evidence completeness counts latest-run findings
<em>other than</em> not-applicable; unknowns stay in the denominator. Correction rate counts cases whose
changed facts were rechecked after initial assessment over assessed cases. Median resolution uses closed cases only and
shows its sample size. Tasks marked tentative come from unverified-procedure date calculations.</p></details>
<div class="kpis">
<div class="kpi"><div class="n num">{esc(metrics.get('open_cases_total',0))}</div><div class="l">Active cases</div><div class="s num">{esc(metrics.get('cases_total',0))} supplied in scope</div></div>
<div class="kpi"><div class="n num">{esc(n_action)}</div><div class="l">Findings needing action</div><div class="s num">possible concerns + issues identified, of {esc(n_findings)} latest-run findings</div></div>
<div class="kpi"><div class="n num">{esc(n_review)}</div><div class="l">Professional review required</div><div class="s">manual-review findings in latest runs</div></div>
<div class="kpi"><div class="n num">{esc(n_unknown + n_unavail)}</div><div class="l">Unknown / unavailable</div><div class="s num">unknown: {esc(n_unknown)} · unavailable (not verified): {esc(n_unavail)}</div></div>
<div class="kpi"><div class="n num">{esc(corr_rate)}</div><div class="l">Corrected cases</div><div class="s num">{esc(corr.get('corrected',0))} of {esc(corr.get('denominator',0))} assessed</div></div>
<div class="kpi"><div class="n num">{esc(med_txt)}</div><div class="l">Median admin. resolution (days)</div><div class="s num">closed cases only, n={esc(med.get('n',0))}</div></div>
</div>
<div class="kpi-strip">
<p><strong>Deadlines &amp; tasks:</strong> <span class="badge st-ok">Verified</span> Verified deadlines due: {esc(ver)} · <span class="badge st-warn">Tentative</span> Tentative (never merged into verified): {esc(ten)} · <span class="badge st-mut">Unknown certainty</span> unknown-certainty: {esc(unver)} · <strong>Open persisted tasks: {esc(len(open_tasks))}</strong> (user-created case tasks — recommendations are not deadlines).</p>
<p>Evidence completeness — Rate: <strong>{esc(evid_rate)}</strong> ({esc(ev.get('numerator',0))} of {esc(ev.get('denominator',0))} assessed, unknowns included){denom0}</p>
</div>
{empty_block}
<div class="grid panel-gap"><div class="card"><h2>Outstanding actions</h2><ul class="action-list">{prio or '<li class="action-item">No outstanding findings in the latest runs.</li>'}</ul></div>
<div class="card"><h2>Cases by status</h2>{_bars(by_status, f"/app/cases{q}")}<h2>Cases by type</h2>{_bars(by_type, f"/app/cases{q}")}</div></div>
<h2>Recent case activity</h2><div class="card">{recent_block}</div>
<div class="action-bar"><a class="btn ghost" href="/pro/findings/sample">SAMPLE finding trace (professional view)</a></div>"""
    return layout("Professional dashboard", content, "overview", demo=demo)


@router.get("/app", response_class=HTMLResponse)
def overview(req: Request):
    demo = req.query_params.get("demo") == "1"
    return HTMLResponse(render_overview("demo" if demo else "real", demo))


# Shared by the standalone checker, case editor and both guided pay forms.
WAGE_FIELDS = [
    ("wage_scope", "Which pay and coverage have you confirmed?",
     "select:ordinary_cash|full_week|exception_or_mixed",
     "Check covered work and no exemption. Ordinary cash excludes overtime, tips, bonuses, gifts, "
     "work expenses and benefits in kind. Review any sector exceptions. Full week is for a learner "
     "allowance including required study time only."),
    ("sector_scope", "Which sector minimum applies?",
     "select:none_higher|contract_cleaning|other_higher",
     "Choose none higher only after checking industry, work location, grade and higher terms including "
     "any qualified wage percentage for learners. Choose contract cleaning only for confirmed SD1 "
     "coverage above 24 hours a month for this employer. Review 24 or fewer separately. Check supervised "
     "cleaning duties and exclusions for managers, administrative staff and bargaining council agreements. "
     "A job title alone is insufficient."),
    ("cleaning_area", "Confirmed SD1 work area (contract cleaning only)", "select:A|B|C",
     "Check Gazette 54075 p.5. A includes Johannesburg, Tshwane and Cape Town. "
     "B covers KwaZulu-Natal. C covers the rest outside A and B."),
    ("collective_scope", "Does a binding collective agreement set a higher rate?",
     "select:none_higher|higher_applies",
     "Check the agreement, parties, council, extensions, job grade, dates and exemptions."),
    ("learner_status", "Learnership only — agreement and employment status",
     "select:registered_new|existing_employee|no_agreement_or_other",
     "Registered new means a current prescribed Skills Development Act section 17 agreement with "
     "learner, employer and accredited provider, registered by the SETA. The learner was not "
     "employed by this employer when the agreement was concluded. Check the employment contract. Clear learner fields for ordinary work."),
    ("nqf_level", "Learnership only — NQF exit level", "number", "Use the qualification record."),
    ("credits_earned", "Learnership only — credits already earned", "number",
     "Use credits earned by the assessment date. Enter zero only if confirmed."),
]

HOURS_FIELDS = [
    ("ordinary_hours_per_day", "Longest ordinary day (hours)", "number", ""),
    ("annual_earnings", "Annual amount (ZAR)", "number", pay_rules.EARNINGS_HINT),
    ("earnings_basis", "Is this confirmed statutory earnings or a gross / cost-to-company total?",
     "select:statutory|gross", ""),
    ("hours_scope", "Do standard working-time limits otherwise apply?",
     "select:standard|exception_or_variation", pay_rules.SCOPE_HINT),
]


KIND_FIELDS = {
    "incident": [("allegation", "What happened (allegation — not proof)", "textarea", "Describe events; statements are not proof."),
                 ("employee_response", "Employee response", "textarea", "Leave blank if not obtained — recorded as missing."),
                 ("policy_version", "Policy / rule version used", "text", ""),
                 ("witnesses", "Witness references (comma-separated)", "text", ""),
                 ("evidence_links", "Evidence references (comma-separated)", "text", "")],
    "misconduct": [("allegation", "Allegation", "textarea", ""),
                   ("employee_response", "Employee response", "textarea", "Blank = missing, never agreement."),
                   ("policy_version", "Disciplinary policy version", "text", ""),
                   ("witnesses", "Witness references", "text", ""),
                   ("evidence_links", "Evidence references", "text", "")],
    "pay": [("pay_amount", "Pay amount (ZAR)", "number", "Number only, e.g. 6250"),
            ("pay_basis", "How is pay calculated?", "select:hourly|weekly|monthly", "Per hour / week / month. Monthly needs hours per week below."),
            ("worker_category", "Worker category", "select:standard|farm|domestic|epwp|learnership", "Unsure? Leave unselected — the check will say unknown."),
            ("ordinary_hours_per_week", "Ordinary hours per week", "number", ""),
            ("days_per_week", "Days worked per week", "number", "Determines the daily limit (BCEA s9)."),
            ("assessment_date", "Date to assess (the pay period date)", "date", "Minimum wage changed on 1 March 2026."),
            *WAGE_FIELDS, *HOURS_FIELDS],
    "contract": [("contract_text", "Contract or policy text", "textarea", "Paste text here, or use the Contracts tool to upload a file."),
                 ("policy_version", "Document version / date", "text", "")],
    "grievance": [("category", "Category", "select:general|harassment|discrimination|bullying|unfair_treatment|other", "Harassment/discrimination escalate immediately."),
                  ("complainant_ref", "Complainant reference (minimal ID — no national ID numbers)", "text", ""),
                  ("respondent_ref", "Respondent reference", "text", ""),
                  ("conflict_of_interest", "Conflict of interest (who must not handle this?)", "text", "")],
    "ccma": [("forum_question", "Forum", "select:unknown|ccma|bargaining_council", "CCMA unless a bargaining council covers your sector."),
             ("referral_type", "Referral type", "select:dismissal|unfair_labour_practice", "Dismissal: 30 days (LRA s191). Other disputes differ."),
             ("event_date", "Event / trigger date", "date", "The date the dismissal/act occurred — disputed dates are flagged."),
             ("service_date", "Date the document was served/received", "date", ""),
             ("disputed_trigger", "Is the trigger date disputed?", "select:yes|no|unknown|na", "")],
}
KIND_LABELS = {"incident": "Incident", "misconduct": "Disciplinary procedure", "pay": "Pay & hours",
               "contract": "Contract", "grievance": "Grievance (sensitive)", "ccma": "CCMA notice"}


def _correction_fields(kind, facts):
    fields = list(KIND_FIELDS[kind])
    if kind == "misconduct":
        fields.append(("dismissal_ground", "Dismissal ground (scope check — this checklist covers misconduct only)",
                       "select:misconduct|incapacity|operational_requirements|other_or_disputed|unknown|na",
                       "Select misconduct only if applicable; other or disputed grounds require qualified review."))
        fields.extend((key, label, "select:yes|no|unknown|na", "") for key, label in dismissal_rules._CHECKS)
        fields.append(("exceptional_circumstances", "Exceptional circumstances recorded (Code item 11(6))",
                       "select:yes|no|unknown|na", ""))
    if kind == "grievance":
        fields.extend([("immediate_safety", "Is anyone currently unsafe?", "select:yes|no|unknown|na", ""),
                       ("description", "Description as reported", "textarea", ""),
                       ("outcome_wanted", "Outcome requested", "text", ""),
                       ("other_text", "Other category details", "text", "")])
    if kind == "misconduct" and any(k in facts for k in ("dismissal_date", "event_date", "trigger_disputed", "referral_type")):
        fields += KIND_FIELDS["ccma"]
    if kind == "contract" and "contract_date" in facts:
        fields.append(("contract_date", "Document date as supplied", "text", ""))
    return fields


def _kind_fields_html(kind, values=None, prefix="f_", correction=False):
    values = values or {}
    fields = _correction_fields(kind, values) if correction else KIND_FIELDS[kind]
    return (GRIEVANCE_HELP if kind == "grievance" else "") + f'<div class="formgrid">{_fields_html(fields, values, prefix, correction)}</div>'


def _fields_html(fields, values, prefix, correction=False):
    conflicts = ccma_dates.notice_conflicts(values) if correction else []
    out = []
    for name, label, typ, hint in fields:
        value = values.get(name, "")
        ident = prefix + name
        if name in conflicts:
            value = ""
            hint += " Conflicting recorded answers. Enter a reviewed answer or leave blank to keep the conflict open."
        if typ in ("number", "date") and value in ("unknown", "na"):
            hint += " Recorded as " + ("unknown" if value == "unknown" else "not applicable") + ". Leave blank to keep."
            value = ""
        h = f'<span class="hint">{esc(hint)}</span>' if hint else ""
        wrap_cls = ' class="field-full"' if typ == "textarea" else ""
        inner = f'<label for="{ident}">{esc(label)} {h}</label>'
        if typ == "textarea":
            inner += f'<textarea id="{ident}" name="{name}">{esc(value)}</textarea>'
        elif typ.startswith("select:"):
            options = typ[7:].split("|")
            if isinstance(value, bool):
                value = "yes" if value else "no"
            if value and value not in options:
                options.append(value)
            opts = "".join(f'<option value="{esc(o)}"{" selected" if value == o else ""}>'
                           f'{esc("Not applicable" if o == "na" else str(o).replace("_", " "))}</option>' for o in options)
            inner += f'<select id="{ident}" name="{name}"><option value="">I don’t know</option>{opts}</select>'
        else:
            attrs = ' step="any" min="0"' if typ == "number" else ""
            inner += f'<input id="{ident}" name="{name}" type="{typ}"{attrs} value="{esc(value)}">'
        out.append(f'<div{wrap_cls}>{inner}</div>')
    return "".join(out)


def _validate_fields(fields, submitted):
    types = {key: typ for key, _, typ, _ in fields}
    for key, value in submitted.items():
        if key not in types:
            raise ValueError("Unexpected field for this case type.")
        typ = types[key]
        if not value:
            continue
        if typ.startswith("select:") and value not in typ[7:].split("|"):
            raise ValueError(f"Invalid choice for {key}.")
        if typ == "date" and date.fromisoformat(value).isoformat() != value:
            raise ValueError(f"Invalid date for {key}.")
        if typ == "number":
            number = pay_rules._dec(value)
            if number is None or number < 0:
                raise ValueError(f"Invalid number for {key}.")
            if key == "days_per_week" and (not 1 <= number <= 7 or number != number.to_integral_value()):
                raise ValueError("Days worked must be a whole number from 1 to 7.")


def _new_case_form(mode, kind="incident"):
    q = _demo_q(mode)
    chips = "".join(f'<a class="btn {"teal" if k == kind else "ghost"}" href="/app/cases/new?kind={k}{"&demo=1" if mode == "demo" else ""}">{esc(v)}</a> ' for k, v in KIND_LABELS.items())
    return f"""<div class="card" id="new-case"><h2>New case — {esc(KIND_LABELS.get(kind, kind))}</h2>
<div class="action-bar">{chips}</div>
<form method="post" action="/app/cases{q}"><input type="hidden" name="kind" value="{esc(kind)}">
<div class="formgrid"><div><label for="title">Case title</label><input id="title" name="title" required placeholder="e.g. Late shifts — March"></div>
<div><p class="hint" style="margin-top:2rem">Only the fields relevant to this case type are shown.</p></div></div>
{_kind_fields_html(kind)}
<div class="action-bar"><button class="btn" type="submit">Create case</button><a class="btn ghost" href="/app/cases{q}">Cancel</a></div></form></div>"""


@router.get("/app/cases/new", response_class=HTMLResponse)
def new_case_page(req: Request):
    mode = _mode(req)
    if not _ok(_ensure(mode)):
        return _locked(mode, "cases", "New case")
    kind = req.query_params.get("kind") or "incident"
    if kind not in KIND_FIELDS:
        kind = "incident"
    demo_note = f'<div class="demo-banner" role="status">{_demo_badge(mode)} <span>Creating a synthetic case inside the isolated demo vault.</span></div>' if mode == "demo" else ""
    return _page("New case", f'<div class="docket-head"><div class="eyebrow">Evidence Docket · Case Intake</div><h1>New case</h1></div>{demo_note}{_new_case_form(mode, kind)}', "cases", mode)


@router.get("/app/cases", response_class=HTMLResponse)
def cases_page(req: Request):
    from app.ui.theme import fmt_sast
    mode = _mode(req)
    if mode == "demo":
        seed_demo()
    v = _ensure(mode)
    if not _ok(v):
        return _locked(mode, "cases", "Cases")
    q = _demo_q(mode)
    needle = (req.query_params.get("q") or "").lower()
    fkind = req.query_params.get("kind") or ""
    fstatus = req.query_params.get("status") or ""
    all_cases = list_cases(mode)
    total_all = len(all_cases)
    open_all = sum(1 for c in all_cases if (c.get("status_payload") or c["status"]) != "closed")
    closed_all = total_all - open_all
    cases = all_cases
    if needle:
        cases = [c for c in cases if needle in c["title"].lower()]
    if fkind:
        cases = [c for c in cases if c["kind"] == fkind]
    if fstatus:
        cases = [c for c in cases if (c.get("status_payload") or c["status"]) == fstatus]
    rows = "".join(
        f'<tr>'
        f'<td class="num-cell"><span class="case-id" style="margin-bottom:0">{esc(c["id"][:8])}</span></td>'
        f'<td><strong><a href="/app/cases/{c["id"]}{q}">{esc(c["title"])}</a></strong></td>'
        f'<td><span class="badge {"st-bad" if c["kind"] == "grievance" else "st-mut"}">{esc(KIND_LABELS.get(c["kind"], c["kind"]))}</span></td>'
        f'<td><span class="badge {"st-teal" if (c.get("status_payload") or c["status"]) != "closed" else "st-mut"}">{esc(c.get("status_payload") or c["status"])}</span></td>'
        f'<td class="num-cell">{esc(fmt_sast(c["created"]))}</td>'
        f'</tr>'
        for c in cases
    )
    kind_opts = "".join(f'<option value="{esc(k)}"{" selected" if fkind == k else ""}>{esc(v)}</option>' for k, v in KIND_LABELS.items())
    demo_note = (
        f'<div class="demo-banner" role="status">{_demo_badge(mode)} '
        f'<span>Synthetic demonstration workspace — {total_all} case(s) in the isolated demo vault.</span></div>'
        if mode == "demo" else ""
    )
    return _page("Cases", f"""<div class="docket-head">
<div class="eyebrow">Evidence Docket · Case Register</div>
<h1>Cases</h1>
<p>Stored cases in the {'isolated demo vault (synthetic data only)' if mode == 'demo' else 'personal vault (synthetic data only)'}. All encrypted payloads remain protected while the vault is locked.</p>
<div class="action-bar"><a class="btn" href="/app/cases/new{q}">+ New case</a></div>
</div>{demo_note}
<div class="kpis">
<div class="kpi"><div class="n num">{total_all}</div><div class="l">Total cases in vault</div><div class="s num">{len(cases)} matching current filter</div></div>
<div class="kpi"><div class="n num">{open_all}</div><div class="l">Open cases</div><div class="s">administratively active</div></div>
<div class="kpi"><div class="n num">{closed_all}</div><div class="l">Closed cases</div><div class="s">administratively closed</div></div>
</div>
<div class="card"><form class="filter-bar" method="get" action="/app/cases{q}">
<div><label for="q">Search titles</label><input id="q" name="q" type="search" value="{esc(req.query_params.get('q') or '')}" placeholder="Filter by title…"></div>
<div><label for="kind">Type</label><select id="kind" name="kind"><option value="">All types</option>{kind_opts}</select></div>
<div><label for="status">Status</label><select id="status" name="status"><option value="">All statuses</option><option value="open"{" selected" if fstatus == "open" else ""}>open</option><option value="closed"{" selected" if fstatus == "closed" else ""}>closed</option></select></div>
<div><button class="btn teal" type="submit">Filter</button></div></form></div>
{('<div class="table-wrap panel-gap"><table><thead><tr><th>Case ID</th><th>Title</th><th>Type</th><th>Status</th><th>Created (SAST)</th></tr></thead><tbody>' + rows + '</tbody></table></div>') if rows else '<div class="card panel-gap"><p>No cases match. <a class="btn" href="/app/cases/new' + q + '">Create a case</a> or <a href="/app?demo=1">explore demo data</a>.</p></div>'}""", "cases", mode)


@router.post("/app/cases", response_class=HTMLResponse)
async def create_case_page(req: Request):
    mode = _mode(req)
    if not _origin_ok(req):
        return _err("Cases", "Cross-origin request rejected.", "cases", mode)
    v = _ensure(mode)
    if not _ok(v):
        return _locked(mode, "cases", "Cases")
    kind = None
    try:
        f = await _form(req, unique=True)
        kind = f.get("kind") or "incident"
        if kind == "grievance":
            if not grievance_origin_ok(req):
                return grievance_error(mode)
            check_grievance_input(f.get("title", ""))
        facts = {k: v2 for k, v2 in f.items() if k not in ("title", "kind") and v2 != ""}
        if kind == "misconduct":
            raw_ground = (f.get("dismissal_ground") or "").strip()
            facts["dismissal_ground"] = raw_ground if raw_ground else "unknown"
        if ccma_dates.notice_conflicts(f):
            raise ValueError("Conflicting notice answers. Review the form and submit one answer per field.")
        if kind not in KIND_FIELDS:
            raise ValueError("Unknown case type.")
        _validate_fields(_correction_fields(kind, facts), facts)
        if kind in ("grievance", "ccma"):
            case_facts.material_findings(kind, facts)
    except ValueError as exc:
        if kind == "grievance":
            return grievance_error(mode)
        return _err("Case not saved", str(exc), "cases", mode)
    cid = create_case(mode, f.get("title") or "Untitled case", kind, facts)
    from fastapi.responses import RedirectResponse
    return RedirectResponse(f"/app/cases/{cid}{_demo_q(mode)}", status_code=303)


CHECKLISTS = {
    "incident": [("allegation", "Allegation recorded (statement, not proof)"), ("employee_response", "Employee response"),
                 ("policy_version", "Policy/rule version referenced"), ("witnesses", "Witness references"),
                 ("evidence_links", "Evidence references")],
    "misconduct": [("allegation", "Allegation"), ("employee_response", "Employee response / opportunity to respond"),
                   ("policy_version", "Disciplinary policy version"), ("evidence_links", "Evidence")],
    "pay": [("pay_amount", "Pay amount"), ("pay_basis", "Pay basis"), ("worker_category", "Worker category"),
            ("ordinary_hours_per_week", "Ordinary hours/week"), ("days_per_week", "Days per week"),
            ("assessment_date", "Assessment date")],
    "contract": [("contract_text", "Contract text supplied")],
    "grievance": [("complainant_ref", "Complainant reference"), ("respondent_ref", "Respondent reference"),
                  ("conflict_of_interest", "Conflict-of-interest recorded (or explicitly none)")],
    "ccma": [("forum_question", "Forum"), ("referral_type", "Referral type"), ("event_date", "Trigger/event date"),
             ("service_date", "Service date")],
}


def _grievance_template(key):
    return key.startswith("grievance") and TEMPLATES.get(key, {}).get("workflow") == "grievance"


def _case_page_html(mode, cid, payload, findings, history, evidence_rows):
    from app.ui.theme import fmt_sa_date, fmt_sast
    q = _demo_q(mode)
    facts = case_facts.current_facts(payload)
    findings = _display_run(payload, findings)
    kind = payload.get("kind", "")
    ev_items = []
    for e in evidence_rows:
        ev_items.append(
            f'<li class="ev-item">'
            f'<div><span class="badge st-teal">Original (encrypted)</span> '
            f'<code class="mono num">{esc(e["id"][:8])}…</code></div>'
            f'<div class="ev-meta">'
            f'<span>sha256: <code class="mono num">{esc(e["sha256"][:16])}…</code></span>'
            f'<span class="num">{esc(e["size_bytes"])} bytes</span>'
            f'<span>{esc(e["content_type"] or "unknown type")}</span>'
            f'</div></li>'
        )
        for w in payload.get("evidence_warnings", {}).get(e["id"], []):
            ev_items.append(
                f'<li class="ev-item ev-extracted" role="alert">'
                f'<div><span class="badge st-warn">Extracted text</span> <strong>Extraction warning for <code class="mono">{esc(e["id"][:8])}</code></strong></div>'
                f'<div>{esc(w)}</div></li>'
            )
    ev = "".join(ev_items)
    parties = "".join(f"<tr><th>{esc(FACT_LABELS.get(k, k.replace('_', ' ')))}</th><td>{esc(v if not isinstance(v, (dict, list)) else json.dumps(v))}</td></tr>"
                      for k, v in facts.items() if any(s in k for s in ("ref", "respondent", "complainant", "employee", "witness")))
    chron_items = []
    for e in (facts.get("events") or []):
        chron_items.append(
            f'<li class="tl-item">'
            f'<div class="tl-date num">{esc(fmt_sa_date(e.get("date")))}</div>'
            f'<div class="tl-body"><strong>{esc(e.get("title"))}</strong> '
            f'<span class="badge st-mut">As recorded</span> '
            f'<span class="hint">(as recorded; may be disputed)</span></div></li>'
        )
    if kind == "ccma":
        if facts.get("event_date"):
            chron_items.append(
                f'<li class="tl-item">'
                f'<div class="tl-date num">{esc(fmt_sa_date(facts.get("event_date")))}</div>'
                f'<div class="tl-body"><strong>Recorded trigger / event date</strong> '
                f'<span class="badge st-mut">Unverified</span> '
                f'<span class="hint">(self-reported; verify trigger date)</span></div></li>'
            )
        if facts.get("service_date"):
            chron_items.append(
                f'<li class="tl-item">'
                f'<div class="tl-date num">{esc(fmt_sa_date(facts.get("service_date")))}</div>'
                f'<div class="tl-body"><strong>Recorded service date</strong> '
                f'<span class="badge st-mut">Unverified</span> '
                f'<span class="hint">(proof of service unconfirmed)</span></div></li>'
            )
        for _f in findings:
            _dl = (_f.get("inputs") or {}).get("deadline_tentative")
            if _dl:
                chron_items.append(
                    f'<li class="tl-item is-tentative">'
                    f'<div class="tl-date num">{esc(fmt_sa_date(_dl))}</div>'
                    f'<div class="tl-body"><strong>Tentative referral deadline</strong> '
                    f'<span class="badge st-warn">Tentative — unverified</span> '
                    f'<span class="hint">(manual review required; never treat as verified)</span></div></li>'
                )
    chron = "".join(chron_items)
    checklist = ""
    for key, label in CHECKLISTS.get(kind, [("allegation", "Core facts recorded")]):
        value = facts.get(key)
        if value == "na":
            state, st_cls = "recorded as not applicable", "st-mut"
        elif value in case_facts.UNRECORDED or not str(value).strip():
            state = "unknown" if value == "unknown" else "missing"
            st_cls = "st-warn"
        elif key == "forum_question" and value not in ("ccma", "bargaining_council"):
            state, st_cls = "confirmation unavailable", "st-warn"
        else:
            state, st_cls = "entered (self-reported, unverified)", "st-teal"
        checklist += f'<li class="check-item"><span class="badge {st_cls}">{esc(label)} — {esc(state)}</span></li>'
    if kind == "ccma":
        checklist += '<li class="check-item"><span>Proof of service unconfirmed. A service date alone cannot verify service.</span><span class="badge st-warn">Unverified</span></li>'
    if evidence_rows:
        checklist += '<li class="check-item"><span>Documents uploaded. Relevance and verification require human review.</span><span class="badge st-copper">Human review</span></li>'
    else:
        checklist += '<li class="check-item"><span>No supporting documents uploaded. Verification unavailable.</span><span class="badge st-mut">Unavailable</span></li>'
    missing_all = sorted({m for f in findings for m in (f.get("missing") or [])})
    outstanding = ("<ul>" + "".join(f"<li>{esc(m)}</li>" for m in missing_all) + "</ul>") if missing_all else "<p>Nothing recorded as missing in the latest run.</p>"
    tasks = ""
    if kind == "ccma":
        try:
            review = case_facts.notice_review(facts)
            tasks = '<ul class="check-list">' + _notice_tasks(review) + "</ul>"
            if not review["deadline_display"]["deadline"]:
                tasks += '<p><span class="badge st-copper">Human Review Required</span> No deadline is displayed. Manual review required.</p>'
            elif any(f.get("inputs", {}).get("deadline_tentative") for f in findings):
                tasks += (f'<div class="tl-item is-tentative" style="margin:.6rem 0">'
                          f'<div class="tl-date num">{esc(fmt_sa_date(review["deadline_display"]["deadline"]))}</div>'
                          f'<div class="tl-body"><span class="badge st-warn">Tentative — unverified</span> '
                          f'Tentative date for manual review: <strong class="num">{esc(fmt_sa_date(review["deadline_display"]["deadline"]))}</strong>.</div></div>')
            else:
                tasks += "<p>Run the assessment to review the tentative date.</p>"
            tasks += f'<div class="notice">{esc(ccma_dates.CALENDAR_WARNING)}</div>'
        except ValueError:
            tasks = "<p>Checklist unavailable. Correct the dates and forum before reassessment.</p>"
    else:
        rems = [f.get("remediation") for f in findings if f.get("remediation")]
        tasks = "<ul>" + "".join(f"<li>{esc(r)}</li>" for r in rems[:6]) + "</ul>" if rems else "<p>No tasks from findings.</p>"
    hist_html = ""
    for ts, run in history:
        hist_html += f'<details><summary>Assessment run — <span class="num">{esc(fmt_sast(ts))}</span> (<span class="num">{len(run)}</span> findings)</summary>{_findings_html(_display_run(payload, run))}</details>'
    for change in payload.get("corrections", []):
        previous = case_facts.canonical(change["before"])
        detail = "".join(f"<li><strong>{esc(k)}</strong> — {esc(previous.get(k, '(missing)'))} → {esc(v)}</li>"
                         for k, v in change["changes"].items())
        hist_html += (f'<details><summary>Correction to version <span class="num">{esc(change["version"])}</span> — '
                      f'<span class="num">{esc(fmt_sast(change["at"]))}</span></summary><ul>{detail}</ul></details>')
    docs = ""
    drafts = facts.get("draft_history") or []
    for d in drafts:
        _miss = ", ".join(d.get("missing") or []) or "none"
        docs += f'<li class="check-item"><span>Draft <code class="mono">{esc(d.get("template"))}</code> generated <span class="num">{esc(fmt_sast(d.get("at")))}</span></span><span class="hint">missing fields at generation: {esc(_miss)}</span></li>'
    sensitive_badge = '<div class="sensitive-strip" role="note"><span class="badge st-bad">SENSITIVE — visible to anyone using this open workspace</span></div>' if kind == "grievance" else ""
    _ptasks = (facts.get("tasks") or [])
    ptasks_html = ""
    for t in _ptasks:
        _done = t.get("status") == "done"
        _notes = "".join(f'<li><span class="num">{esc(fmt_sast(n.get("at")))}</span>: {esc(n.get("text"))}</li>' for n in (t.get("notes") or []))
        _due = fmt_sa_date(t.get("due_date")) if t.get("due_date") else "none set"
        ptasks_html += (f'<li class="task-item{" is-done" if _done else ""}">'
                        f'<div><span class="badge {"st-ok" if _done else "st-teal"}">{"Done" if _done else "Open"}</span> '
                        f'<strong>{esc(t.get("title"))}</strong></div>'
                        f'<div class="hint">owner: {esc(t.get("owner_ref") or "unassigned")} · your target date: <span class="num">{esc(_due)}</span> (administrative, not statutory)'
                        f'{" · completed " + esc(fmt_sast(t.get("completed_at"))) if _done else ""}</div>'
                        + (f"<ul>{_notes}</ul>" if _notes else "")
                        + f"""<form class="task-form" method="post" action="/app/cases/{cid}/tasks/{esc(t.get('id'))}/toggle{q}">
<input name="note" placeholder="Completion note (optional)" aria-label="Completion note"><button class="btn ghost" type="submit">{'Reopen' if _done else 'Mark complete'}</button></form></li>""")
    _find_forms = ""
    for f in findings:
        if f.get("remediation"):
            _find_forms += (f'<form method="post" action="/app/cases/{cid}/tasks/add{q}" style="display:inline">'
                            f'<input type="hidden" name="title" value="{esc(f.get("remediation")[:120])}">'
                            f'<input type="hidden" name="rule_id" value="{esc(f.get("rule_id") or "")}">'
                            f'<button class="btn ghost" type="submit">+ Task from “{esc(human_rule(f.get("rule_id")))}”</button></form> ')
    _doc_order = {"grievance": [key for key in TEMPLATES if _grievance_template(key)],
                  "pay": ["pay_assessment_summary", "request_for_information"],
                  "contract": ["contract_review_summary", "contract_amendment_proposal"],
                  "ccma": ["dispute_preparation_summary", "evidence_index", "ccma_bundle_index_cover"],
                  "misconduct": ["incident_record", "counselling_memo", "employee_response_record", "meeting_preparation_checklist"],
                  "incident": ["incident_record", "employee_response_record", "request_for_information"]}.get(kind, ["incident_record"])
    _doc_opts = "".join(f'<option value="{esc(t)}">{esc(TEMPLATES[t]["title"])}</option>' for t in _doc_order if t in TEMPLATES)
    _relevant = {
        "pay": f'<a href="/app/pay?case_id={cid}{"&demo=1" if mode=="demo" else ""}">Pay &amp; hours check</a>',
        "ccma": f'<a href="/app/ccma?case_id={cid}{"&demo=1" if mode=="demo" else ""}">CCMA review</a> · <a href="/app/challenge?case_id={cid}{"&demo=1" if mode=="demo" else ""}">Case challenger</a>',
        "grievance": f'<a href="/app/grievances{"?demo=1" if mode=="demo" else ""}">Grievance handling (sensitive)</a> · <a href="/app/challenge?case_id={cid}{"&demo=1" if mode=="demo" else ""}">Case challenger</a>',
        "contract": f'<a href="/app/contracts">Contract audit tool</a> · <a href="/app/challenge?case_id={cid}{"&demo=1" if mode=="demo" else ""}">Case challenger</a>',
    }.get(kind, f'<a href="/app/challenge?case_id={cid}{"&demo=1" if mode=="demo" else ""}">Case challenger</a> · <a href="/app/dismissal">Discipline procedure check</a> · <a href="/app/ccma?case_id={cid}{"&demo=1" if mode=="demo" else ""}">CCMA review</a>')
    demo_note = (
        f'<div class="demo-banner" role="status">{_demo_badge(mode)} '
        f'<span>Viewing a synthetic demonstration case in the isolated demo vault.</span></div>'
        if mode == "demo" else ""
    )
    return f"""<div class="case-head docket-head">
<span class="case-id">CASE {esc(cid[:12])}</span>
<h1>{esc(payload.get('title'))}</h1>
<div class="docket-meta">
<span class="badge {"st-bad" if kind == "grievance" else "st-copper"}">{esc(KIND_LABELS.get(kind, kind))}</span>
<span class="badge {"st-teal" if payload.get('status') != 'closed' else 'st-mut'}">{esc(payload.get('status'))}</span>
<span class="badge st-mut">{'Demo workspace' if mode == 'demo' else 'Personal vault (synthetic only)'}</span>
<span class="num">Record version {esc(payload.get('version'))} · created {esc(fmt_sast(payload.get('created')))}</span>
</div>
{sensitive_badge}
</div>{demo_note}
<nav class="tabs" aria-label="Case sections"><a href="#tab-overview">Overview</a><a href="#tab-chronology">Chronology</a><a href="#tab-evidence">Evidence</a><a href="#tab-findings">Findings</a><a href="#tab-tasks">Tasks &amp; deadlines</a><a href="#tab-documents">Documents</a><a href="#tab-history">History</a></nav>
<h2 id="tab-overview">Case overview</h2><div class="card"><p>{esc(facts.get('allegation') or facts.get('contract_text', '')[:200] or 'No summary recorded yet.')}</p>
<div class="action-bar"><form method="post" action="/app/cases/{cid}/assess{q}"><button class="btn" type="submit">Run assessment</button></form>
<form method="post" action="/app/cases/{cid}/close{q}"><button class="btn ghost" type="submit">{'Reopen case' if payload.get('status') == 'closed' else 'Close case (administrative)'}</button></form></div>
<p class="hint">Assessment tools for this case type: {_relevant}</p></div>
<h2>Parties and references</h2><div class="card">{('<div class="table-wrap"><table><tbody>' + parties + '</tbody></table></div>') if parties else '<p>No party references recorded yet.</p>'}</div>
<h2 id="tab-chronology">Chronology</h2><div class="card">{('<ol class="tl-list">' + chron + '</ol>') if chron else '<p>No dated events recorded. Allegations are recorded as statements above, not established facts.</p>'}</div>
<h2>Evidence checklist</h2><div class="card"><ul class="check-list">{checklist}</ul><p class="hint">Missing means not yet supplied — it is never treated as negative evidence.</p></div>
<h2 id="tab-evidence">Evidence</h2><div class="card">
<div class="card-tint" style="margin-bottom:.75rem"><span class="badge st-copper">Integrity note</span> <strong>SHA-256 records file integrity, not truthfulness.</strong> A hash only confirms the stored original bytes have not changed since upload — it does not verify authenticity, accuracy, or truth. Original files stay encrypted and unmodified; extracted text warnings appear separately below.</div>
<ul class="ev-list">{ev or '<li class="ev-item">No evidence uploaded yet.</li>'}</ul>
<form method="post" enctype="multipart/form-data" action="/app/cases/{cid}/evidence{q}">
<label for="file">Upload evidence (PDF, DOCX, TXT or CSV — max 10 MiB; original stored encrypted, never modified)</label>
<input id="file" name="file" type="file" required><div class="action-bar"><button class="btn" type="submit">Upload &amp; extract text</button></div></form></div>
<h2 id="tab-findings">Findings (latest assessment)</h2>{_findings_html(findings)}
<h2>Outstanding information</h2><div class="card">{outstanding}</div>
<h2 id="tab-tasks">Tasks and deadlines</h2><div class="card">
<h3>Your case tasks</h3><ul class="task-list">{ptasks_html or '<li class="task-item">No tasks yet. Create one from a finding below or use the form.</li>'}</ul>
<form method="post" action="/app/cases/{cid}/tasks/add{q}"><div class="formgrid">
<div><label for="task_title">Task</label><input id="task_title" name="title" required></div>
<div><label for="task_owner">Owner reference (optional)</label><input id="task_owner" name="owner_ref"></div>
<div><label for="task_due">Your target date (administrative only — never a statutory deadline)</label><input id="task_due" name="due_date" type="date"></div></div>
<div class="action-bar"><button class="btn" type="submit">Add task</button></div></form>
<div class="action-bar">{_find_forms}</div>
<p class="hint">Completing a task records administration only — it never changes a legal finding. Reassessment never duplicates an identical open task.</p>
<h3>Recommended actions &amp; statutory dates</h3>{tasks}</div>
<h2 id="tab-documents">Documents</h2><div class="card">
<form method="post" action="/app/cases/{cid}/document{q}"><label for="template">Suggested templates for this case type <span class="hint">(all are administrative drafts, not official forms)</span></label>
<select id="template" name="template">{_doc_opts}</select>
<div class="action-bar"><button class="btn teal" type="submit">Generate draft document (.docx)</button></div></form>
<ul class="check-list">{docs or '<li class="check-item">No drafts generated for this case yet.</li>'}</ul>
<form method="post" action="/app/cases/{cid}/bundle{q}" class="panel-gap">{_bundle_confirmation(payload)}<button class="btn ghost" type="submit">Export evidence bundle (.txt)</button></form>
<div class="notice" style="margin-bottom:0">Exports are unencrypted files and may contain sensitive information — store them safely. Drafts are labelled and unsigned.</div></div>
<h2>Correct information, then re-run</h2><div class="card"><form method="post" action="/app/cases/{cid}/correct{q}">
<input type="hidden" name="case_revision" value="{esc(cid)}:{esc(payload.get('version', 1))}">
{_kind_fields_html(kind, facts, prefix="", correction=True) if kind in KIND_FIELDS else "Correction unavailable for this historical type."}
<div class="action-bar"><button class="btn" type="submit">Save correction</button></div></form>
<p class="hint">Saving creates a new record version; previous assessment runs below are preserved, never overwritten.</p></div>
<h2 id="tab-history">Audit history</h2><div class="card"><p>Assessment snapshots only. See Settings for workflow audit limits.</p><p class="num">Record version {esc(payload.get('version'))} · {len(history)} assessment run(s) preserved.</p>{hist_html or '<p>No assessment runs yet.</p>'}</div>
<div class="action-bar"><a class="btn ghost" href="/app/cases{q}">← All cases</a></div>"""
@router.get("/app/cases/{cid}", response_class=HTMLResponse)
def case_page(req: Request, cid: str):
    mode = _mode(req); v = _ensure(mode)
    if not _ok(v):
        return _locked(mode, "cases", "Case")
    payload = get_case(mode, cid)
    if payload is None:
        return _err("Case", "Case not found in this vault.", "cases", mode)
    ev = _store(mode).query("SELECT id,sha256,size_bytes,content_type FROM evidence WHERE case_id=?", (cid,))
    history = load_findings_history(mode, cid)
    corrections = payload.get("corrections") or []
    banner = ""
    if corrections and corrections[-1]["prior_runs"] == len(history):
        banner = ('<div class="notice" role="status">Saved. Re-run the assessment to update findings. '
                  'Previous runs are preserved in Audit history.</div>')
    latest = history[-1][1] if history else []
    return _page("Case", banner + _case_page_html(mode, cid, payload, latest, history, [dict(r) for r in ev]), "cases", mode)


def assessment_error(mode, message, status=409):
    q = _demo_q(mode)
    return _page(
        "Assessment not saved",
        f'<div class="docket-head"><div class="eyebrow">Evidence Docket</div><h1>Assessment not saved</h1></div>'
        f'<div class="err" role="alert">{esc(message)} '
        f'Check the case list. If the case is available, review it and run the assessment again.</div>'
        f'<div class="action-bar"><a class="btn" href="/app/cases{q}">View cases</a></div>',
        "cases",
        mode,
        status,
        next_path=f"/app/cases{q}",
    )


@router.post("/app/cases/{cid}/assess", response_class=HTMLResponse)
async def assess_page(req: Request, cid: str):
    mode = _mode(req); v = _ensure(mode)
    if not _ok(v):
        return _locked(mode, "cases", "Case")
    try:
        if assess_case(mode, cid) is None:
            return assessment_error(mode, "Case not found.", 400)
    except AssessmentConflict as exc:
        return assessment_error(mode, str(exc))
    except sqlite3.Error:
        return assessment_error(mode, "The database could not complete the assessment.", 500)
    except ValueError as exc:
        return _err("Case", f"Assessment not saved. Correct the case information. {exc}", "cases", mode)
    from fastapi.responses import RedirectResponse
    return RedirectResponse(f"/app/cases/{cid}{_demo_q(mode)}", status_code=303)


def _correction_conflict(mode, cid):
    q = _demo_q(mode)
    return _page(
        "Correction not saved",
        f'<div class="docket-head"><div class="eyebrow">Evidence Docket</div><h1>Correction not saved</h1></div>'
        f'<div class="err" role="alert">This form does not match the current case version. '
        f'Nothing was changed. Reload the case, review the latest answers and enter your correction again.</div>'
        f'<div class="action-bar"><a class="btn" href="/app/cases/{esc(cid)}{q}">Reload case</a></div>',
        "cases",
        mode,
        409,
        next_path=f"/app/cases/{cid}{q}",
    )


@router.post("/app/cases/{cid}/correct", response_class=HTMLResponse)
async def correct_page(req: Request, cid: str):
    mode = _mode(req); v = _ensure(mode)
    if not _ok(v):
        return _locked(mode, "cases", "Case")
    try:
        f = await _form(req, unique=True)
    except ValueError as exc:
        return _err("Correction not saved", str(exc), "cases", mode)
    payload, original_nonce = _case_snapshot(mode, cid)
    if payload is None:
        return _err("Case", "Case not found.", "cases", mode)
    # Legacy clients can only target the initial version, never a newer edit.
    revision = f.pop("case_revision", None)
    if revision is None and (payload.get("version", 1) != 1 or payload.get("corrections")):
        return _correction_conflict(mode, cid)
    if revision is not None and revision != f"{cid}:{payload.get('version', 1)}":
        return _correction_conflict(mode, cid)
    facts = payload.get("facts") or {}
    kind = payload["kind"]
    if kind not in KIND_FIELDS:
        return _err("Correction", "Unsupported historical case type.", "cases", mode)
    if kind == "grievance" and not grievance_origin_ok(req):
        return grievance_error(mode)
    current = case_facts.current_facts(payload)
    conflicts = ccma_dates.notice_conflicts(current)
    if conflicts and revision is None:
        return _correction_conflict(mode, cid)
    fields = _correction_fields(kind, current)
    if f.keys() - {name for name, *_ in fields}:
        if kind == "grievance":
            return grievance_error(mode)
        return _err("Correction not saved", "Unexpected field for this case type.", "cases", mode)
    changes = {}
    for key, value in f.items():
        if kind == "misconduct" and key == "dismissal_ground":
            stripped = value.strip()
            value = stripped if stripped else "unknown"
        # Conflicting fields render blank until the user supplies a reviewed value.
        old = "" if key in conflicts else current.get(key, "")
        if isinstance(old, bool):
            old = "yes" if old else "no"
        if value.replace("\r\n", "\n") == str(old).replace("\r\n", "\n"):
            continue
        if not value and old in ("unknown", "na") and any(
                name == key and typ in ("date", "number") for name, _, typ, _ in fields):
            continue
        changes[key] = value
    try:
        _validate_fields(fields, changes)
        if kind in ("grievance", "ccma", "misconduct"):
            case_facts.material_findings(kind, {**facts, **changes})
    except ValueError as exc:
        if kind == "grievance":
            return grievance_error(mode)
        return _err("Correction not saved", str(exc), "cases", mode)
    if not changes:
        return case_page(req, cid)
    history = load_findings_history(mode, cid)
    if history:
        payload.setdefault("runs_before_first_correction", len(history))
    payload["version"] = int(payload.get("version", 1)) + 1
    editable = {key for key, *_ in fields} | set(case_facts.ALIASES)
    payload.setdefault("corrections", []).append({
        "at": _now(), "version": payload["version"], "prior_runs": len(history),
        "before": {k: v for k, v in facts.items() if k in editable}, "changes": changes})
    payload["facts"] = {**facts, **changes}
    nonce, ct = v.encrypt_record(json.dumps(payload).encode(), _case_ctx(mode, cid))
    # Every payload write replaces the nonce, including writes that do not bump version.
    with _store(mode).transaction() as store:
        saved = store.execute(
            "UPDATE cases SET payload_enc=?,payload_nonce=?,updated_at=? WHERE id=? AND payload_nonce=?",
            (ct, nonce, _now(), cid, original_nonce))
        if saved.rowcount != 1:
            return _correction_conflict(mode, cid)
        store.record_event("case.corrected", cid)
    from fastapi.responses import RedirectResponse
    return RedirectResponse(f"/app/cases/{cid}?saved=1{'&demo=1' if mode=='demo' else ''}", status_code=303)


@router.post("/app/cases/{cid}/close", response_class=HTMLResponse)
async def close_page(req: Request, cid: str):
    mode = _mode(req); v = _ensure(mode)
    if not _ok(v):
        return _locked(mode, "cases", "Case")
    with _store(mode).transaction(immediate=True) as store:
        payload = get_case(mode, cid)
        if payload is None:
            return _err("Case", "Case not found.", "cases", mode)
        payload["status"] = "closed" if payload.get("status") != "closed" else "open"
        payload["closed_date"] = _now()[:10] if payload["status"] == "closed" else None
        payload["version"] = int(payload.get("version", 1)) + 1
        nonce, ct = v.encrypt_record(json.dumps(payload).encode(), _case_ctx(mode, cid))
        saved = store.execute(
            "UPDATE cases SET payload_enc=?,payload_nonce=?,status=?,updated_at=? WHERE id=?",
            (ct, nonce, payload["status"], _now(), cid))
        if saved.rowcount != 1:
            raise sqlite3.IntegrityError("Status was not saved")
        store.record_event("case.closed" if payload["status"] == "closed" else "case.reopened", cid)
    from fastapi.responses import RedirectResponse
    return RedirectResponse(f"/app/cases/{cid}{_demo_q(mode)}", status_code=303)


def _update_payload(mode, cid, mutate, *, task_id=None):
    v = _ensure(mode); payload = get_case(mode, cid)
    if payload is None:
        return None
    action = mutate(payload)
    if task_id and not action:
        return payload
    nonce, ct = v.encrypt_record(json.dumps(payload).encode(), _case_ctx(mode, cid))
    saved = _store(mode).execute(
        "UPDATE cases SET payload_enc=?,payload_nonce=?,updated_at=? WHERE id=?", (ct, nonce, _now(), cid))
    if saved.rowcount != 1:
        raise sqlite3.IntegrityError("Case update was not saved")
    if task_id:
        _store(mode).record_event(action, f"{cid}/{task_id}")
    return payload


@router.post("/app/cases/{cid}/tasks/add", response_class=HTMLResponse)
async def task_add(req: Request, cid: str):
    mode = _mode(req); f = await _form(req)
    if not _ok(_ensure(mode)):
        return _locked(mode, "cases", "Tasks")
    title = (f.get("title") or "").strip()
    if not title:
        return _err("Tasks", "Task title is required.", "cases", mode)
    rule_id = f.get("rule_id") or ""

    tid = Store.new_id()[:12]

    def _add(p):
        if p.get("kind") == "grievance":
            check_grievance_input(f)
        facts = p.get("facts") or {}
        tasks = list(facts.get("tasks") or [])
        for t in tasks:  # dedupe: same open title+rule never duplicated by reassessment
            if t.get("status") != "done" and t.get("title") == title and t.get("rule_id", "") == rule_id:
                return False
        tasks.append({"id": tid, "title": title, "rule_id": rule_id,
                      "owner_ref": (f.get("owner_ref") or "").strip(),
                      "due_date": (f.get("due_date") or "").strip(),  # user-defined admin date, never statutory
                      "status": "open", "notes": [], "created": _now()})
        p["facts"] = {**facts, "tasks": tasks}
        return "task.added"

    return _change_task(mode, cid, tid, _add)


def _change_task(mode, cid, tid, mutate):
    try:
        with _store(mode).transaction(immediate=True):
            if _update_payload(mode, cid, mutate, task_id=tid) is None:
                return _err("Tasks", "Case not found.", "cases", mode)
    except GrievancePrivacyError:
        return grievance_error(mode)
    from fastapi.responses import RedirectResponse
    return RedirectResponse(f"/app/cases/{cid}{_demo_q(mode)}#tab-tasks", status_code=303)


@router.post("/app/cases/{cid}/tasks/{tid}/toggle", response_class=HTMLResponse)
async def task_toggle(req: Request, cid: str, tid: str):
    mode = _mode(req); f = await _form(req)
    if not _ok(_ensure(mode)):
        return _locked(mode, "cases", "Tasks")

    def _tog(p):
        if p.get("kind") == "grievance":
            check_grievance_input(f)
        facts = p.get("facts") or {}
        tasks = list(facts.get("tasks") or [])
        for t in tasks:
            if t.get("id") == tid:
                t["status"] = "done" if t.get("status") != "done" else "open"
                note = (f.get("note") or "").strip()
                if note:
                    t.setdefault("notes", []).append({"at": _now(), "text": note})
                if t["status"] == "done":
                    t["completed_at"] = _now()
                p["facts"] = {**facts, "tasks": tasks}
                return "task.completed" if t["status"] == "done" else "task.reopened"

    return _change_task(mode, cid, tid, _tog)


@router.post("/app/cases/{cid}/evidence", response_class=HTMLResponse)
async def evidence_page(req: Request, cid: str):
    mode = _mode(req); v = _ensure(mode)
    if not _ok(v):
        return _locked(mode, "cases", "Case")
    form = await req.form()
    upload = form.get("file")
    if not isinstance(upload, UploadFile):
        return _err("Evidence", "No file received.", "cases", mode)
    data = await upload.read()
    if len(data) > 10 * 1024 * 1024:
        return _err("Evidence", "File exceeds the 10 MiB limit.", "cases", mode)
    ex = ingest_extract(data, upload.content_type or "")
    eid = Store.new_id()
    nonce, ct = v.encrypt_record(data, f"evidence:{eid}:v1")
    warnings = list(ex["warnings"])
    expected = {".pdf": "application/pdf", ".txt": "text/plain", ".csv": "text/csv",
                ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
    suffix = os.path.splitext(upload.filename or "")[1].lower()
    if data and suffix in expected and expected[suffix] != ex["detected_type"]:
        warnings.append(f"File extension {suffix} does not match detected content ({ex['detected_type']}).")
    with _store(mode).transaction(immediate=True) as store:
        if not store.query("SELECT 1 FROM cases WHERE id=?", (cid,)):
            return _err("Evidence", "Case not found.", "cases", mode)
        saved = store.execute(
            "INSERT INTO evidence(id,case_id,org_id,sha256,size_bytes,content_type,original_enc,nonce,created_at,page_count) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (eid, cid, mode, ex["sha256"], ex["size_bytes"], ex["detected_type"], ct, nonce, _now(), len(ex["pages"])))
        if saved.rowcount != 1:
            raise sqlite3.IntegrityError("Evidence was not saved")
        if warnings:
            _update_payload(mode, cid, lambda p: p.setdefault("evidence_warnings", {}).update({eid: warnings}))
        store.record_event("evidence.added", f"{cid}/{eid}")
    from fastapi.responses import RedirectResponse
    return RedirectResponse(f"/app/cases/{cid}{_demo_q(mode)}", status_code=303)


@router.post("/app/cases/{cid}/document", response_class=HTMLResponse)
async def case_document(req: Request, cid: str):
    mode = _mode(req); v = _ensure(mode)
    if not _ok(v):
        return _locked(mode, "cases", "Case")
    f = await _form(req); payload = get_case(mode, cid)
    tmpl = f.get("template") or ("grievance_acknowledgement" if payload.get("kind") == "grievance" else "counselling_memo")
    if tmpl not in TEMPLATES:
        return _err("Documents", "Unknown template.", "cases", mode)
    if payload.get("kind") == "grievance" and not _grievance_template(tmpl):
        return _err("Documents", "Confidential grievance cases only use grievance templates from the case page. "
                    "Disciplinary/counselling documents are never suggested for harassment grievances.", "cases", mode)
    draft = render_draft(tmpl, {"employee_ref": (payload.get("facts") or {}).get("complainant_ref", "EMP-REF"),
                                "subject": payload.get("title", ""), "date": _now()[:10]})
    # Draft version history (appended to the case record, never overwriting).
    facts = payload.get("facts") or {}
    hist = list(facts.get("draft_history") or [])
    hist.append({"template": tmpl, "at": _now(), "missing": draft.get("missing") or []})
    payload["facts"] = {**facts, "draft_history": hist}
    _nonce, _ct = v.encrypt_record(json.dumps(payload).encode(), _case_ctx(mode, cid))
    _store(mode).execute("UPDATE cases SET payload_enc=?,payload_nonce=?,updated_at=? WHERE id=?", (_ct, _nonce, _now(), cid))
    return Response(draft["docx_bytes"], media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="draft-{cid[:8]}.docx"'})


def _bundle_confirmation(payload):
    if payload.get("kind") != "grievance":
        return ""
    return ('<label class="check"><input type="checkbox" name="confirm_grievance" value="yes"> '
            'I confirm this confidential grievance bundle export (authorised recipient only)</label>')


def _bundle_evidence(mode, cid):
    return _store(mode).query(
        "SELECT id,sha256,size_bytes,content_type,page_count FROM evidence "
        "WHERE case_id=? ORDER BY created_at,rowid", (cid,))


def _bundle_exhibits(rows, cid):
    if any(not row["page_count"] for row in rows):
        return None
    return [{"id": e["id"], "title": f"Exhibit {e['id'][:8]}", "sha256": e["sha256"],
             "pages": e["page_count"], "case_id": cid} for e in rows]


_PAGINATION_ERROR = "Pagination unavailable because an exhibit has no recorded pages."


@router.post("/app/cases/{cid}/bundle", response_class=HTMLResponse)
async def case_bundle(req: Request, cid: str):
    mode = _mode(req); v = _ensure(mode)
    if not _ok(v):
        return _locked(mode, "cases", "Case")
    payload = get_case(mode, cid)
    if payload is None:
        return _err("Case", "Case not found.", "cases", mode)
    if payload.get("kind") == "grievance" and (await _form(req)).get("confirm_grievance") != "yes":
        return _err("Case", "Explicit confirmation is required to export confidential grievance material.",
                    "cases", mode)
    ev = _bundle_evidence(mode, cid)
    exhibits = _bundle_exhibits(ev, cid)
    if exhibits is None:
        return _err("Bundle", _PAGINATION_ERROR, "cases", mode)
    bundle = build_bundle({"id": cid, "title": payload.get("title", "")}, exhibits, now_iso=_now())
    text = "Labour Shield evidence bundle index (DRAFT — CCMA acceptance is not guaranteed)\n\n" + \
           json.dumps(bundle["manifest"], indent=1)
    return Response(text.encode(), media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="bundle-{cid[:8]}.txt"'})


# ------------------------------------------------------------------ tools

def _tool_page(title, active, mode, intro, form_html):
    demo_note = (
        f'<div class="demo-banner" role="status">{_demo_badge(mode)} '
        f'<span>Running in the isolated synthetic demo workspace.</span></div>'
        if mode == "demo" else ""
    )
    return _page(
        title,
        f'<div class="docket-head"><div class="eyebrow">Evidence Docket · Specialist Tool</div>'
        f'<h1>{esc(title)}</h1><p>{intro}</p></div>{demo_note}<div class="card">{form_html}</div>',
        active,
        mode,
    )


@router.get("/app/pay", response_class=HTMLResponse)
def pay_page(req: Request):
    mode = _mode(req)
    p = req.query_params
    return _tool_page("Pay and working hours", "pay", mode,
        "Two separate checks: (1) minimum wage — is the hourly equivalent at least the verified minimum for the "
        "category and date? (2) working time — are ordinary hours within BCEA s9 limits for the working week? "
        "We check the earnings threshold and other exceptions before applying ordinary-hours limits.",
        f"""<form method="post">
<fieldset><legend>Pay</legend><div class="formgrid">
<div><label for="pay_amount">Pay amount (ZAR)</label><input id="pay_amount" name="pay_amount" type="number" step="any" min="0" value="{esc(p.get('pay_amount',''))}"></div>
<div><label for="pay_basis">Pay basis <span class="hint">how the amount is calculated</span></label><select id="pay_basis" name="pay_basis"><option value="">I don't know</option><option value="hourly"{" selected" if p.get('pay_basis')=="hourly" else ""}>per hour</option><option value="weekly"{" selected" if p.get('pay_basis')=="weekly" else ""}>per week</option><option value="monthly"{" selected" if p.get('pay_basis')=="monthly" else ""}>per month (needs hours/week below)</option></select></div>
<div><label for="worker_category">Worker category <span class="hint">sets which minimum applies</span></label><select id="worker_category" name="worker_category"><option value="">I don't know</option><option value="standard"{" selected" if p.get('worker_category')=="standard" else ""}>Standard</option><option value="farm"{" selected" if p.get('worker_category')=="farm" else ""}>Farm</option><option value="domestic"{" selected" if p.get('worker_category')=="domestic" else ""}>Domestic</option><option value="epwp"{" selected" if p.get('worker_category')=="epwp" else ""}>EPWP</option><option value="learnership"{" selected" if p.get('worker_category')=="learnership" else ""}>Learnership</option></select></div>
<div><label for="assessment_date">Assessment date</label><input id="assessment_date" name="assessment_date" type="date" value="{esc(p.get('assessment_date',''))}"><span class="hint">The minimum wage changed on 1 March 2026.</span></div>
</div></fieldset>
<fieldset><legend>Minimum wage coverage</legend>{_fields_html(WAGE_FIELDS, {}, "")}</fieldset>
<fieldset><legend>Working time</legend><div class="formgrid">
<div><label for="ordinary_hours_per_week">Ordinary hours per week</label><input id="ordinary_hours_per_week" name="ordinary_hours_per_week" type="number" step="any" min="0"></div>
<div><label for="days_per_week">Days per week</label><input id="days_per_week" name="days_per_week" type="number" min="1" max="7"><span class="hint">Where s9 applies, the default is 9h/day for up to 5 days and 8h/day otherwise.</span></div>
{_fields_html(HOURS_FIELDS, {}, "")}
</div></fieldset>
{_case_select(mode, p.get('case_id',''))}
<p><button class="btn" type="submit">Check pay and hours</button></p></form>""")


@router.post("/app/pay", response_class=HTMLResponse)
async def pay_submit(req: Request):
    mode = _mode(req)
    q = _demo_q(mode)
    try:
        f = await _form(req, unique=True)
    except ValueError as exc:
        return _err("Pay and hours", str(exc), "pay", mode)
    findings = [wage_finding(f), *working_time_findings(f)]
    steps = "".join(
        f'<tr><td><code class="mono">{esc(x.get("rule_id"))}</code></td>'
        f'<td class="mono num">{esc(json.dumps(x.get("inputs") or {}, default=str))}</td></tr>'
        for x in findings
    )
    return _page(
        "Pay result",
        f'<div class="docket-head"><div class="eyebrow">Evidence Docket · Pay &amp; Hours</div>'
        f'<h1>Pay and working hours — result</h1></div>'
        f'{_maybe_attach(mode, f.get("case_id"), findings)}{_findings_html(findings)}'
        f'<h2>Calculation steps &amp; assumptions</h2>'
        f'<details><summary>View raw calculation inputs &amp; trace</summary>'
        f'<div class="table-wrap"><table><thead><tr><th>Rule ID</th><th>Inputs</th></tr></thead><tbody>{steps}</tbody></table></div></details>'
        f'<div class="action-bar"><a class="btn ghost" href="/app/pay{q}">Back</a></div>',
        "pay",
        mode,
    )


CONTRACT_SCOPE_BANNER = """<div class="notice">
<strong>Scope limit — written-particulars presence screen only (not substantive-lawfulness certification).</strong>
This tool checks whether candidate <strong>BCEA s29(1)(a)–(p)</strong> written particulars appear in the supplied text.
It does <strong>not</strong> verify enforceability, overall lawfulness, or compliance with statutory minimums — a clause
flagged as found (<code>manual_review</code>) may still be incomplete or substantively unlawful (for example, excessive
ordinary hours, sub-minimum annual leave, tips counted toward minimum wage, or unilateral pay cuts).
<ul>
<li>Check working hours &amp; earnings-threshold exclusions (BCEA ss 6(3), 9(1)) and National Minimum Wage exclusions (NMWA s5 — excluding tips, allowances and benefits in kind) plus sectoral determinations separately in <a href="/app/pay">Pay &amp; working hours</a>.</li>
<li>Verify annual leave (BCEA s20: at least 21 consecutive days or agreed 1-in-17 accrual), sick/family responsibility leave, deductions (BCEA s34), notice (BCEA s37) and variation/consent restrictions with qualified legal review.</li>
<li><strong>Statutory exclusions:</strong> BCEA s28(1) excludes employees working under 24 hours/month from Chapter 4 (including s29); s28(2) excludes employers with fewer than 5 employees and domestic workers from s29(1)(n), (o) and (p). Missing text in one document does not void the employment contract or prove non-compliance if stated in another incorporated document.</li>
<li><strong>Probation</strong> is optional and not a mandatory BCEA s29(1) particular; where present, review duration, evaluation and suitability rules under the <em>Code of Practice: Dismissal</em> (Gazette 53294, effective 4 September 2025).</li>
</ul>
</div>"""


@router.get("/app/contracts", response_class=HTMLResponse)
def contracts_page(req: Request):
    return _tool_page("Employment contracts", "contracts", _mode(req),
        "Paste contract/policy text or upload a PDF/DOCX/TXT. Clause candidates are located by page/paragraph; "
        "classification is unconfirmed until you verify it. Scanned pages are flagged, never treated as absent clauses.",
        f"""{CONTRACT_SCOPE_BANNER}<form method="post" enctype="multipart/form-data"><label for="file">Upload document (optional)</label><input id="file" name="file" type="file">
<label for="text">…or paste text</label><textarea id="text" name="text"></textarea>
{_case_select(_mode(req))}
<p><button class="btn" type="submit">Audit contract text</button></p></form>""")


@router.post("/app/contracts", response_class=HTMLResponse)
async def contracts_submit(req: Request):
    form = await req.form()
    upload = form.get("file")
    if isinstance(upload, UploadFile) and upload.filename:
        data = await upload.read(); ex = ingest_extract(data, upload.content_type or "")
        warns = "".join(f"<li>{esc(w)}</li>" for w in ex["warnings"])
    else:
        ex = ingest_extract(str(form.get("text") or "").encode(), "text/plain"); warns = ""
    clauses = classify_clauses(ex)
    findings = audit_contract(ex, {})
    mode = _mode(req)
    case_id = str(form.get("case_id") or "")
    saved_note = ""
    reviews = []
    for i, c in enumerate(clauses[:30]):
        st = str(form.get(f"review_{i}") or "unconfirmed")
        cat = c.get("category") or c.get("clause_type") or c.get("type") or "unclassified"
        reviews.append({"type": cat, "locator": c.get("locator"),
                        "excerpt": (c.get("text") or "")[:300], "review_status": st})
    if case_id and _ok(_ensure(mode)) and get_case(mode, case_id) is not None and any(
            str(form.get(f"review_{i}") or "") not in ("", "unconfirmed") for i in range(len(reviews))):
        payload = get_case(mode, case_id)
        payload["facts"] = {**(payload.get("facts") or {}), "clause_reviews": reviews}
        payload["version"] = int(payload.get("version", 1)) + 1
        _v = _ensure(mode)
        _n, _ct = _v.encrypt_record(json.dumps(payload).encode(), _case_ctx(mode, case_id))
        _store(mode).execute("UPDATE cases SET payload_enc=?,payload_nonce=?,updated_at=? WHERE id=?", (_ct, _n, _now(), case_id))
        saved_note = '<div class="okbox" role="status">Clause review states saved to the case (new record version; original contract text unchanged).</div>'
    cl_rows = ""
    for i, c in enumerate(clauses[:30]):
        cat = c.get("category") or c.get("clause_type") or c.get("type") or "unclassified"
        sel = "".join(f'<option value="{s}"{" selected" if reviews[i]["review_status"] == s else ""}>{s}</option>'
                      for s in ("unconfirmed", "confirmed", "potentially_problematic", "missing_or_unclear"))
        cl_rows += (f'<tr><td><code>{esc(cat)}</code><br><span class="hint">{esc(c.get("locator"))}</span></td>'
                    f'<td>{esc((c.get("text") or "")[:300])}</td>'
                    f'<td><label for="review_{i}">Your review</label><select id="review_{i}" name="review_{i}">{sel}</select></td></tr>')
    clause_form = (f'<div class="card"><form method="post" action="/app/contracts/save-reviews">'
                   f'<input type="hidden" name="case_id" value="{esc(case_id)}">'
                   f'<input type="hidden" name="reviews_json" value="{esc(json.dumps(reviews))}">'
                   f'<div class="table-wrap"><table><thead><tr><th>Candidate clause</th><th>Extracted text (source-located)</th><th>Manual review</th></tr></thead><tbody>{cl_rows}</tbody></table></div>'
                   f'<div class="action-bar"><button class="btn" type="submit">Save clause reviews to case</button></div></form></div>') if cl_rows else ""
    return _page("Contract audit", f'<div class="docket-head"><div class="eyebrow">Evidence Docket · Contract Audit</div><h1>Employment contracts — audit</h1></div>{CONTRACT_SCOPE_BANNER}{saved_note}'
                 + (f'<div class="notice"><strong>Extraction warnings:</strong><ul>{warns}</ul></div>' if warns else "")
                 + (f"<h2>Clause review</h2>{clause_form}" if clause_form else '<div class="card"><p>No clause candidates located in the extracted text (scanned pages are flagged above — absence of text is not absence of a clause).</p></div>')
                 + f"<h2>Checks</h2>{_findings_html(findings)}", "contracts", mode)


_DISMISSAL_CATS = {"notified_of_allegations": "Code guideline — fair procedure (item 11(4)(a))",
                   "opportunity_to_respond": "Code guideline — fair procedure (item 11(2))",
                   "representation_offered": "Code guideline — fair procedure (item 11(4)(c))",
                   "language_opportunity_recorded": "Code guideline — fair procedure (item 11(4)(d))",
                   "investigation_held": "Code guideline — fair procedure (item 11(3))",
                   "decision_maker_independent": "Record-keeping recommendation (fairness record)",
                   "sanction_consideration_recorded": "Contextual consideration (items 9–10) — not a sanction instruction"}

DISMISSAL_SCOPE_BANNER = """<div class="notice">
<strong>Scope limit — misconduct procedure only.</strong>
This checklist screens documented procedural steps for <strong>misconduct</strong> dismissals under the
<em>Code of Practice: Dismissal</em> (Gazette 53294, effective 4 September 2025, which repealed and replaced
Schedule 8 of the LRA and the 1999 Operational Requirements Code). It does <strong>not</strong> cover:
<ul>
<li><strong>Incapacity or probation</strong> (poor performance, ill-health/injury, incompatibility, or suitability during probation — probation dismissal disputes may require compulsory CCMA con-arb under LRA s191(5A)(a));</li>
<li><strong>Operational requirements / retrenchment</strong> (LRA s189 / large-scale s189A and BCEA s41 severance — never pre-select staff before consultation);</li>
<li><strong>Automatically unfair or disputed dismissals</strong> (LRA s187, e.g. pregnancy, age, transfer-related s197/s187(1)(g), discrimination or protected disclosures — generally exclusive Labour Court jurisdiction under LRA s191(5)(b)(i), higher compensation cap under s194(3)); or</li>
<li><strong>Constructive dismissal</strong> or disputed employment/dismissal status.</li>
</ul>
This tool records completeness of procedural facts only. It <strong>never</strong> determines employee guilt,
prescribes a sanction, or certifies substantive fairness — even when every checklist item is marked Yes.
If another ground applies or is disputed, seek qualified South African labour-law review promptly.
</div>"""

CCMA_FORM711_NOTE = (
    '<div class="notice"><strong>CCMA referral reminder:</strong> '
    'When referring a dispute to the CCMA, LRA Form 7.11 must be served on the other party '
    'and proof of service attached. Verify current CCMA rules before filing; this tool does not serve or file documents.</div>'
)


@router.post("/app/contracts/save-reviews", response_class=HTMLResponse)
async def save_clause_reviews(req: Request):
    mode = _mode(req); f = await _form(req)
    case_id = f.get("case_id") or ""
    if not case_id:
        return _err("Contracts", "Select a case first (unlock the vault in Settings), then re-run the audit from that case's contract tool.", "contracts", mode)
    v = _ensure(mode)
    if not _ok(v) or get_case(mode, case_id) is None:
        return _err("Contracts", "Vault locked or case not found in this workspace.", "contracts", mode)
    try:
        reviews = json.loads(f.get("reviews_json") or "[]")
    except Exception:
        reviews = []
    # Merge submitted review_<i> states (form fields) if present.
    for i, r in enumerate(reviews):
        st = f.get(f"review_{i}")
        if st:
            r["review_status"] = st
    payload = get_case(mode, case_id)
    payload["facts"] = {**(payload.get("facts") or {}), "clause_reviews": reviews}
    payload["version"] = int(payload.get("version", 1)) + 1
    _n, _ct = v.encrypt_record(json.dumps(payload).encode(), _case_ctx(mode, case_id))
    _store(mode).execute("UPDATE cases SET payload_enc=?,payload_nonce=?,updated_at=? WHERE id=?", (_ct, _n, _now(), case_id))
    from fastapi.responses import RedirectResponse
    return RedirectResponse(f"/app/cases/{case_id}{_demo_q(mode)}", status_code=303)


@router.get("/app/dismissal", response_class=HTMLResponse)
def dismissal_page(req: Request):
    mode = _mode(req)
    ground_opts = "".join(
        f'<option value="{esc(v)}">{esc(lbl)}</option>'
        for v, lbl in [("", "I don\u2019t know — verify ground before relying on checklist"),
                       *dismissal_rules.DISMISSAL_GROUNDS,
                       ("unknown", "Unknown / not yet established")]
    )
    ground_card = (
        '<div class="card-tint panel-gap">'
        '<label for="dismissal_ground" style="margin-top:0"><strong>Stated or suspected dismissal ground</strong></label>'
        '<span class="hint">Select the reason for dismissal. Misconduct-specific checks are only applied '
        'when misconduct applies; incapacity, probation, retrenchment, and other/disputed grounds are routed to manual review.</span>'
        f'<select id="dismissal_ground" name="dismissal_ground">{ground_opts}</select></div>'
    )
    rows = ""
    for k, label in dismissal_rules._CHECKS:
        radios = "".join(f'<label><input type="radio" name="{k}" value="{v}"> {esc(lbl)}</label>'
                         for v, lbl in [("yes", "Yes"), ("no", "No"), ("unknown", "Unknown"), ("na", "Not applicable")])
        rows += (f'<div class="q-card"><strong>{esc(label)}</strong><br>'
                 f'<span class="hint">{esc(_DISMISSAL_CATS.get(k, ""))}. The Code phrases these as expectations (“usually should”), '
                 f'with exceptional-circumstance departures possible — they are not all statutory absolutes.</span>'
                 f'<div class="radio-row" style="margin:.45rem 0">{radios}</div>'
                 f'<label for="{k}__evidence">Evidence reference / explanation (optional)</label>'
                 f'<input id="{k}__evidence" name="{k}__evidence" type="text"></div>')
    return _tool_page("Dismissal & disciplinary procedures", "discipline", mode,
        "Answer each item explicitly. This records procedural completeness only — it never determines guilt "
        "or recommends a sanction, and advisory items are labelled as such.",
        f'{DISMISSAL_SCOPE_BANNER}{CCMA_FORM711_NOTE}<form method="post">{ground_card}{rows}'
        f'<label class="check"><input type="checkbox" name="exceptional_circumstances" value="yes"> Exceptional circumstances recorded (Code item 11(6))</label>'
        f'{_case_select(mode)}<div class="action-bar"><button class="btn" type="submit">Run procedure check</button></div></form>')


@router.post("/app/dismissal", response_class=HTMLResponse)
async def dismissal_submit(req: Request):
    mode = _mode(req); f = await _form(req)
    facts = {}
    raw_ground = (f.get("dismissal_ground") or "").strip()
    facts["dismissal_ground"] = raw_ground if raw_ground else "unknown"
    for k, _ in dismissal_rules._CHECKS:
        v = f.get(k)
        facts[k] = True if v == "yes" else False if v == "no" else "na" if v == "na" else None
        ev = (f.get(f"{k}__evidence") or "").strip()
        if ev:
            facts[f"{k}__evidence_note"] = ev
    if f.get("exceptional_circumstances") == "yes":
        facts["exceptional_circumstances"] = True
    try:
        findings = dismissal_rules.assess_procedure(facts)
    except ValueError as exc:
        return _err("Dismissal & disciplinary procedures", str(exc), "discipline", mode)
    return _page("Dismissal check", f'<div class="docket-head"><div class="eyebrow">Evidence Docket · Dismissal &amp; Discipline</div><h1>Dismissal &amp; discipline — result</h1></div>{DISMISSAL_SCOPE_BANNER}{CCMA_FORM711_NOTE}{_maybe_attach(mode, f.get("case_id"), findings)}{_findings_html(findings)}', "discipline", mode)


# Static help is safe to show before any answers, including on invalid input.
GRIEVANCE_HELP = """<div class="notice">
<strong>Prioritise safety. This prototype cannot provide private reporting.</strong>
If in immediate danger, move to safety and contact emergency services now (SAPS 10111).
Avoid unsafe contact. Arrange protection before the next shift, including avoiding lone work together.
<p>For harassment or discrimination, report promptly through a safe internal channel.
Bypass anyone implicated. Escalate immediately to an independent, qualified HR/IR professional.
Employers should consult the parties, act promptly to stop harm, explain reporting options
and guard against retaliation. Preserve original messages and dated notes securely outside this tool.
Keep identities confidential and share only as needed for safety and a fair process.
Seek union or legal advice promptly about external options, including the CCMA and time limits.</p>
<p>For disability or accommodation concerns, discuss barriers and possible adjustments privately
with the worker. Describe the workplace issue here using synthetic references only.
Omit IDs, diagnoses and clinical details. Pattern checks can miss sensitive information.
This tool does not investigate, notify anyone or decide liability.</p></div>"""


def grievance_error(mode):
    return _page("Check grievance",
                 '<div class="docket-head"><div class="eyebrow">Evidence Docket · Grievances</div><h1>Check grievance</h1></div>'
                 + GRIEVANCE_HELP
                 + '<div role="alert" class="err">Nothing was saved. Check for duplicate or invalid answers. '
                 'Remove ID numbers and clinical details and use minimal synthetic references.</div>',
                 "grievances", mode, 400)


def _referer_ok(raw_referer: str, expected: str) -> bool:
    try:
        parsed = urlsplit(raw_referer)
        username = parsed.username
        password = parsed.password
    except ValueError:
        return False
    if (not parsed.scheme or not parsed.netloc or username is not None
            or password is not None):
        return False
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}" == expected


def grievance_origin_ok(req, *, allow_opaque_same_origin: bool = False) -> bool:
    # Same-origin browser submissions only. Headerless local clients remain supported.
    # On /guided* routes (Referrer-Policy: no-referrer), browsers serialize the Origin
    # header as "null" and omit Referer, while sending the forbidden Fetch Metadata
    # header Sec-Fetch-Site: same-origin. Accept opaque "null" Origin ONLY on those
    # routes when Sec-Fetch-Site is explicitly "same-origin" and any co-present
    # Referer matches the expected origin without userinfo.
    hosts = req.headers.getlist("host")
    origins = req.headers.getlist("origin")
    fetch_sites = req.headers.getlist("sec-fetch-site")
    referers = req.headers.getlist("referer")
    if len(hosts) != 1 or len(origins) > 1 or len(fetch_sites) > 1 or len(referers) > 1:
        return False
    host = hosts[0].strip().lower()
    if not host:
        return False
    expected = f"{req.url.scheme}://{host}"
    fetch_site = fetch_sites[0].strip().lower() if fetch_sites else None
    if fetch_site is not None and fetch_site != "same-origin":
        return False
    origin = origins[0] if origins else None
    if origin is None:
        if referers:
            return _referer_ok(referers[0], expected)
        return True
    if origin == "null":
        if not (allow_opaque_same_origin and fetch_site == "same-origin"):
            return False
        if referers:
            return _referer_ok(referers[0], expected)
        return True
    return origin == expected


@router.get("/app/grievances", response_class=HTMLResponse)
def grievance_page(req: Request):
    mode = _mode(req)
    return _tool_page("Grievances", "grievances", mode,
        "Synthetic data only. Grievances appear in the ordinary case list. <strong>Do not enter SA ID numbers or medical details</strong> — basic pattern checks "
        "reject obvious ID numbers, but they cannot reliably detect all sensitive information: please enter minimal references only. "
        "Harassment/discrimination allegations require immediate qualified escalation.",
        f"""{GRIEVANCE_HELP}<form method="post"><div class="formgrid">
<div><label for="category">Category</label><select id="category" name="category"><option value="general">General grievance</option><option value="harassment">Harassment</option><option value="discrimination">Discrimination</option><option value="bullying">Bullying</option><option value="unfair_treatment">Unfair treatment</option><option value="other">Other (describe below)</option></select></div>
<div><label for="immediate_safety">For harassment/discrimination: is anyone currently unsafe?</label><select id="immediate_safety" name="immediate_safety"><option value="">I don't know</option><option value="yes">Yes — urgent qualified help needed</option><option value="no">No immediate danger reported</option></select></div>
<div class="field-full"><label for="description">Workplace concern (optional, no clinical details)</label><textarea id="description" name="description"></textarea></div>
<div><label for="other_text">Other — describe (only if “Other”)</label><input id="other_text" name="other_text"></div>
<div><label for="complainant_ref">Complainant reference</label><input id="complainant_ref" name="complainant_ref"></div>
<div><label for="respondent_ref">Respondent reference</label><input id="respondent_ref" name="respondent_ref"></div>
<div><label for="conflict_of_interest">Conflict of interest (who must not handle this?)</label><input id="conflict_of_interest" name="conflict_of_interest"></div>
</div><div class="sensitive-strip panel-gap"><span class="badge st-bad">Sensitive flag</span> Sensitive flag only. No role-based access controls apply to grievances.</div>
<div class="action-bar"><button class="btn" type="submit">Record grievance &amp; assess</button></div></form>""")


@router.post("/app/grievances", response_class=HTMLResponse)
async def grievance_submit(req: Request):
    mode = _mode(req)
    if not grievance_origin_ok(req):
        return grievance_error(mode)
    try:
        facts = await _form(req, unique=True)
        fields = _correction_fields("grievance", facts)
        _validate_fields(fields, facts)
        findings = case_facts.grievance(facts)
    except ValueError:
        return grievance_error(mode)
    cat = facts.get("category") or "unspecified"
    saved = ""
    v = _ensure(mode)
    if _ok(v):
        cid, case_nonce = create_case_snapshot(mode, f"Grievance — {cat}", "grievance", facts)
        try:
            save_findings(mode, cid, findings, case_nonce)
        except AssessmentConflict as exc:
            return assessment_error(mode, str(exc))
        q = _demo_q(mode)
        saved = (f'<div class="okbox" role="status">Confidential grievance case saved in this vault '
                 f'(sensitive flag only, visible in the ordinary case list). <a href="/app/cases/{cid}{q}">Open case</a></div>')
    else:
        saved = '<div class="notice">Intake assessed but <strong>not saved</strong> — unlock the vault in Settings to save a synthetic case.</div>'
    safety = ""
    if facts.get("immediate_safety") == "yes":
        safety = ('<div class="err" role="alert"><strong>Immediate safety concern recorded:</strong> '
                  'contact a qualified IR/HR professional and appropriate emergency services now. This tool does not investigate.</div>')
    return _page("Grievance intake", f'<div class="docket-head"><div class="eyebrow">Evidence Docket · Grievances</div><h1>Grievances — intake review</h1></div>{safety}{GRIEVANCE_HELP}{saved}{_findings_html(findings)}', "grievances", mode)


def _notice_tasks(review):
    return "".join(
        f'<li class="check-item"><span>{esc(task["title"])}</span>'
        f'<span class="badge {"st-ok" if task["done"] else "st-mut"}">{"Done" if task["done"] else "Open"}</span></li>'
        for task in review["tasks"]
    )


@router.get("/app/ccma", response_class=HTMLResponse)
def ccma_page(req: Request):
    return _notice_form(_mode(req), req.query_params)


def _notice_form(mode, values, error=""):
    alert = f'<div class="err" role="alert">{esc(error)} Check the dates/format and try again.</div>' if error else ""
    demo_note = f'<div class="demo-banner" role="status">{_demo_badge(mode)} <span>Running in the isolated synthetic demo workspace.</span></div>' if mode == "demo" else ""
    return _page("CCMA workspace", f"""<div class="docket-head"><div class="eyebrow">Evidence Docket · CCMA Workspace</div><h1>CCMA workspace</h1>
<p>Capture a CCMA notice. Computed dates are TENTATIVE because CCMA Rules commencement is unverified.
Disputed or uncertain information requires manual review. Nothing is filed by this tool.</p></div>{demo_note}
{CCMA_FORM711_NOTE}
{alert}<div class="card"><form method="post">
{_kind_fields_html("ccma", values, prefix="")}
{_case_select(mode, values.get('case_id',''))}
<div class="action-bar"><button class="btn" type="submit">Review notice</button></div></form></div>""",
                 "ccma", mode, status=400 if error else 200)


@router.post("/app/ccma", response_class=HTMLResponse)
async def ccma_submit(req: Request):
    mode = _mode(req)
    f = {}
    try:
        submitted = await _form(req, unique=True)
        allowed = {key for key, *_ in KIND_FIELDS["ccma"]} | set(ccma_dates.NOTICE_ALIASES)
        if submitted.keys() - allowed - {"case_id", "received_date", "condonation_indicator"}:
            raise ValueError("Unexpected notice field. Submit one answer per field.")
        if ccma_dates.notice_conflicts(submitted):
            raise ValueError("Conflicting notice answers. Submit one answer per field.")
        f = submitted
        review = case_facts.notice_review(f)
    except ValueError as exc:
        return _notice_form(mode, f, str(exc))
    deadline = review["deadline_display"]["deadline"]
    urgent = ""
    if deadline and 0 <= (date.fromisoformat(deadline) - _sast_today()).days <= 14:
        urgent = ('<div class="err" role="alert"><strong>URGENT MANUAL REVIEW:</strong> the tentative date is within '
                  '14 days. Verify the trigger date, forum and current CCMA counting rules with a qualified '
                  'practitioner immediately — do not rely on the tentative calculation.</div>')
    findings = review["findings"]
    return _page("CCMA review", f'<div class="docket-head"><div class="eyebrow">Evidence Docket · CCMA Review</div><h1>CCMA workspace — review</h1></div>{urgent}{_maybe_attach(mode, f.get("case_id"), findings)}'
                 f'<div class="notice"><span class="badge st-warn">Tentative — unverified</span> Any displayed date is TENTATIVE. Qualified review is required.</div>{CCMA_FORM711_NOTE}'
                 f'{_findings_html(findings)}<h2>Administrative checklist</h2><div class="card"><ul class="check-list">{_notice_tasks(review)}</ul></div>',
                 "ccma", mode)


@router.get("/app/challenge", response_class=HTMLResponse)
def challenge_page(req: Request):
    mode = _mode(req)
    prefill = {}
    sel = req.query_params.get("case_id") or ""
    v = _ensure(mode)
    if sel and _ok(v):
        p = get_case(mode, sel)
        if p:
            prefill = p.get("facts") or {}
    return _tool_page("Case challenger", "challenge", mode,
        "Adversarial fairness check on a case record: one-sided records, contradictions, alternative explanations "
        "(presented as possibilities to explore, not facts) and conflicts of interest. Never guilt, never a risk score.",
        f"""<form method="post">{_case_select(mode, sel)}
<div class="formgrid">
<div class="field-full"><label for="allegation">Allegation (reported — not established fact)</label><textarea id="allegation" name="allegation">{esc(prefill.get('allegation',''))}</textarea></div>
<div class="field-full"><label for="employee_response">Employee response (blank = missing)</label><textarea id="employee_response" name="employee_response">{esc(prefill.get('employee_response','') if isinstance(prefill.get('employee_response',''), str) else '')}</textarea></div>
<div><label for="witnesses">Witness references</label><input id="witnesses" name="witnesses" value="{esc(prefill.get('witnesses','') if isinstance(prefill.get('witnesses',''), str) else '')}"></div>
<div><label for="evidence_links">Evidence references</label><input id="evidence_links" name="evidence_links" value="{esc(prefill.get('evidence_links','') if isinstance(prefill.get('evidence_links',''), str) else '')}"></div>
<div class="field-full"><label for="alternative_explanations">Alternative explanations considered <span class="hint">possibilities to test, not conclusions</span></label><textarea id="alternative_explanations" name="alternative_explanations">{esc(prefill.get('alternative_explanations','') if isinstance(prefill.get('alternative_explanations',''), str) else '')}</textarea></div>
</div>
<label class="check"><input type="checkbox" name="investigator_same_as_reporter" value="yes"> Investigator also reported the allegation</label>
<div class="action-bar"><button class="btn" type="submit">Run challenger check</button></div></form>""")


@router.post("/app/challenge", response_class=HTMLResponse)
async def challenge_submit(req: Request):
    f = await _form(req)
    case = {"allegation": f.get("allegation") or None, "employee_response": f.get("employee_response") or None,
            "witnesses": [w for w in (f.get("witnesses") or "").split(",") if w.strip()],
            "evidence_links": [e for e in (f.get("evidence_links") or "").split(",") if e.strip()],
            "alternative_explanations": f.get("alternative_explanations") or None}
    if f.get("investigator_same_as_reporter") == "yes":
        # The form records a shared role reference without requiring a name.
        role_ref = "Investigator also reported the allegation, as indicated on the form"
        case.update(reporter=role_ref, investigator=role_ref)
    mode = _mode(req)
    if f.get("case_id") and _ok(_ensure(mode)):
        stored = get_case(mode, f["case_id"])
        if stored and stored.get("kind") in ("incident", "misconduct", "dismissal"):
            case.update(_challenge_evidence(stored.get("facts") or {}))
    findings = challenge_case(case)
    return _page("Challenger result", f'<div class="docket-head"><div class="eyebrow">Evidence Docket · Case Challenger</div><h1>Case challenger — result</h1></div>{_maybe_attach(_mode(req), f.get("case_id"), findings)}{_findings_html(findings)}', "challenge", _mode(req))


@router.get("/app/documents", response_class=HTMLResponse)
def documents_page(req: Request):
    mode = _mode(req)
    sel = req.query_params.get("case_id") or ""
    pre = {}
    templates = TEMPLATES
    v = _ensure(mode)
    if sel and _ok(v):
        p = get_case(mode, sel)
        if p:
            if p.get("kind") == "grievance":
                templates = {k: t for k, t in TEMPLATES.items() if t["workflow"] == "grievance"}
            pf = p.get("facts") or {}
            pre = {"employee_ref": pf.get("complainant_ref") or pf.get("respondent_ref") or "",
                   "subject": p.get("title", "")}
    _tpl_sel = req.query_params.get("template") or ""
    opts = "".join(f'<option value="{esc(k)}"{" selected" if _tpl_sel == k else ""}>{esc(vv["title"])}</option>' for k, vv in templates.items())
    return _tool_page("Documents & evidence", "documents", mode,
        "Generate labelled, editable drafts. Fields prefilled from a case are shown for you to confirm or change before preview — "
        "missing facts appear as [MISSING: …], never invented. No document is signed or sent automatically.",
        f"""<form method="post">{_case_select(mode, sel)}
<div class="formgrid">
<div><label for="template">Template</label><select id="template" name="template">{opts}</select></div>
<div><label for="date">Date</label><input id="date" name="date" type="date"></div>
<div><label for="employee_ref">Employee reference <span class="hint">(confirm the prefilled value)</span></label><input id="employee_ref" name="employee_ref" value="{esc(pre.get('employee_ref',''))}"></div>
<div><label for="subject">Subject</label><input id="subject" name="subject" value="{esc(pre.get('subject',''))}"></div>
</div>
<div class="action-bar"><button class="btn" type="submit">Preview draft</button></div></form>""")


def _studio_case(mode, fields):
    """Validate the selected case before rendering either a preview or a download."""
    cid = fields.get("case_id")
    payload = None
    if cid:
        if not _ok(_ensure(mode)):
            return None, _locked(mode, "documents", "Documents")
        payload = get_case(mode, cid)
        if payload is None:
            return None, _err("Documents", "Case not found.", "documents", mode)
        if payload.get("kind") == "grievance" and TEMPLATES.get(fields.get("template"), {}).get("workflow") != "grievance":
            return None, _err("Documents", "Confidential grievance cases only use grievance templates.",
                              "documents", mode)
    if _grievance_template(fields.get("template", "")):
        try:
            check_grievance_input({k: v for k, v in fields.items() if k != "case_id"})
        except ValueError:
            return None, grievance_error(mode)
    return payload, None


@router.post("/app/documents", response_class=HTMLResponse)
async def documents_submit(req: Request):
    mode = _mode(req); f = await _form(req)
    _p, error = _studio_case(mode, f)
    if error is not None:
        return error
    draft = _render_studio_draft(f)
    _cid = f.get("case_id") or ""
    if _p is not None:
        _facts = _p.get("facts") or {}
        _hist = list(_facts.get("draft_history") or [])
        _hist.append({"template": f.get("template") or "counselling_memo", "at": _now(), "missing": draft.get("missing") or []})
        _p["facts"] = {**_facts, "draft_history": _hist}
        _n, _ct = _ensure(mode).encrypt_record(json.dumps(_p).encode(), _case_ctx(mode, _cid))
        _store(mode).execute("UPDATE cases SET payload_enc=?,payload_nonce=?,updated_at=? WHERE id=?", (_ct, _n, _now(), _cid))
    hidden = "".join(f'<input type="hidden" name="{esc(k)}" value="{esc(v)}">' for k, v in f.items())
    return _page("Draft preview", f'<div class="docket-head"><div class="eyebrow">Evidence Docket · Document Studio</div><h1>Documents — draft preview</h1></div>'
                 f'<div class="card">{draft["html"]}</div>'
                 f'<div class="action-bar">'
                 f'<form method="post" action="/app/documents/download">{hidden}'
                 f'<input type="hidden" name="fmt" value="docx"><button class="btn" type="submit">Download .docx</button></form>'
                 f'<form method="post" action="/app/documents/download">{hidden}'
                 f'<input type="hidden" name="fmt" value="pdf"><button class="btn teal" type="submit">Download .pdf</button></form></div>', "documents", _mode(req))


def _pdf_download(text, title, filename, alternative, mode):
    try:
        content = text_to_pdf(text, title=title)
    except PdfPageLimitError as exc:
        message = (f"{exc} No complete PDF was generated. "
                   f"Shorten the export or download the {alternative} version.")
        return _page("PDF export", f'<h1>PDF export</h1><div class="err" role="alert">{esc(message)}</div>',
                     "documents", mode, 400)
    return Response(content, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/app/documents/download", response_class=HTMLResponse)
async def documents_download(req: Request):
    f = await _form(req); fmt = f.pop("fmt", "docx")
    _, error = _studio_case(_mode(req), f)
    if error is not None:
        return error
    draft = _render_studio_draft(f)
    if fmt == "pdf":
        text, doc_title = html_to_pdf_text(draft["html"])
        return _pdf_download(text, doc_title, "labour-shield-draft.pdf", ".docx", _mode(req))
    return Response(draft["docx_bytes"], media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": 'attachment; filename="labour-shield-draft.docx"'})


def _render_studio_draft(fields):
    template = fields.get("template") or "counselling_memo"
    if template == "counselling_memo":
        fields = dict(fields)
        fields.setdefault("employee_name", fields.get("employee_ref"))
        fields.setdefault("meeting_date", fields.get("date"))
        fields.setdefault("counselling_topic", fields.get("subject"))
    return render_draft(template, fields)


@router.get("/app/reports", response_class=HTMLResponse)
def reports_page(req: Request):
    mode = _mode(req); v = _ensure(mode)
    if not _ok(v):
        return _locked(mode, "documents", "Reports")
    q = _demo_q(mode)
    sel = req.query_params.get("case_id") or ""
    cases = list_cases(mode)
    opts = "".join(f'<option value="{esc(c["id"])}"{" selected" if sel == c["id"] else ""}>{esc(c["title"])}</option>' for c in cases)
    preview = ""
    if sel and get_case(mode, sel) is not None:
        payload = get_case(mode, sel)
        ev = _bundle_evidence(mode, sel)
        exhibits = _bundle_exhibits(ev, sel)
        if exhibits is None:
            idx = f"<li>{_PAGINATION_ERROR}</li>"
        else:
            b = build_bundle({"id": sel, "title": payload.get("title", "")}, exhibits, now_iso=_now())
            idx = "".join(
                f'<li class="ev-item"><div><span class="badge st-teal">Exhibit</span> <strong>{esc(x.get("title"))}</strong></div>'
                f'<div class="ev-meta"><span class="num">pages {esc(x.get("page_range"))}</span>'
                f'<span>sha256: <code class="mono num">{esc((x.get("sha256") or "")[:12])}…</code></span></div></li>'
                for x in b["manifest"].get("exhibits", [])
            )
        checks = "".join(f'<label class="check"><input type="checkbox" name="exhibit" value="{esc(e["id"])}" checked> Include exhibit <code class="mono">{esc(e["id"][:8])}…</code> ({esc(e["content_type"] or "")}, <span class="num">{esc(e["size_bytes"])}</span> bytes)</label>' for e in ev)
        preview = (f'<h2>Bundle index preview — {esc(payload.get("title"))}</h2><div class="card">'
                   f'<form method="post" action="/app/reports/bundle{q}"><input type="hidden" name="case_id" value="{esc(sel)}">{_bundle_confirmation(payload)}'
                   f'<ul class="ev-list">{idx or "<li class=\"ev-item\">No exhibits yet — upload evidence on the case page first.</li>"}</ul>{checks}'
                   f'<label for="fmt">Format</label><select id="fmt" name="fmt"><option value="txt">Text index + manifest</option><option value="pdf">PDF index</option></select>'
                   f'<div class="action-bar"><button class="btn" type="submit">Export selected bundle</button></div></form>'
                   f'<div class="notice" style="margin-bottom:0">Exports are unencrypted. Original evidence stays encrypted in the vault; bundles contain indexes/manifests, not fabricated content.</div></div>')
    demo_note = f'<div class="demo-banner" role="status">{_demo_badge(mode)} <span>Listing cases from the isolated synthetic demo vault.</span></div>' if mode == "demo" else ""
    return _page("Reports & bundles", f"""<div class="docket-head"><div class="eyebrow">Evidence Docket · Reports &amp; Bundles</div><h1>Reports &amp; evidence bundles</h1></div>{demo_note}
<div class="card"><form method="get" action="/app/reports{q}"><label for="case_id">Case (preview its bundle index first)</label>
<select id="case_id" name="case_id">{opts or '<option value="">No cases</option>'}</select>
<div class="action-bar"><button class="btn teal" type="submit">Preview bundle</button></div></form></div>{preview}""", "reports", mode)


@router.post("/app/reports/bundle", response_class=HTMLResponse)
async def reports_bundle(req: Request):
    mode = _mode(req); f = await _form(req); cid = f.get("case_id") or ""
    v = _ensure(mode)
    if not _ok(v):
        return _locked(mode, "documents", "Reports")
    payload = get_case(mode, cid)
    if payload is None:
        return _err("Reports", "Case not found.", "documents", mode)
    if payload.get("kind") == "grievance" and f.get("confirm_grievance") != "yes":
        return _err("Reports", "Confidential grievance material is never silently included in exports. "
                    "Preview the bundle on the Reports page and confirm explicitly if you are authorised.", "documents", mode)
    ev_all = _bundle_evidence(mode, cid)
    # _form keeps the first value per name; re-parse the (Starlette-cached)
    # body for repeated 'exhibit' checkbox values.
    selected = [v for k, v in parse_qsl((await req.body()).decode("utf-8", "replace"), keep_blank_values=True) if k == "exhibit"]
    missing = set(selected).difference(e["id"] for e in ev_all)
    if missing:
        return _err("Reports", "Missing selected exhibits: " + ", ".join(sorted(missing)),
                    "documents", mode)
    ev = [e for e in ev_all if e["id"] in selected]
    exhibits = _bundle_exhibits(ev, cid)
    if exhibits is None:
        return _err("Bundle", _PAGINATION_ERROR, "cases", mode)
    bundle = build_bundle({"id": cid, "title": payload.get("title", "")}, exhibits, now_iso=_now())
    manifest = bundle["manifest"]
    lines = ["Labour Shield evidence bundle index (DRAFT - CCMA acceptance is not guaranteed)", ""]
    for entry in manifest["exhibits"]:
        start, end = entry["page_range"]
        lines.extend([f"{entry['title']} - pages {start}-{end}", f"SHA-256: {entry['sha256']}", ""])
    if not manifest["exhibits"]:
        lines.append("No exhibits")
    text = "\n".join(lines) + "\n\nManifest:\n" + json.dumps(manifest, indent=1)
    if f.get("fmt") == "pdf":
        return _pdf_download(text, f"Evidence bundle index — {cid[:8]}", f"bundle-{cid[:8]}.pdf", ".txt", mode)
    return Response(text.encode(), media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="bundle-{cid[:8]}.txt"'})


@router.get("/app/sources/view", response_class=HTMLResponse)
def source_view(req: Request, file: str = ""):
    name = os.path.basename(file or "")
    path = os.path.join("data/sources", name)
    if not name.endswith(".pdf") or not os.path.isfile(path):
        return _err("Source library", "That local document is not available.", "sources", _mode(req))
    data = open(path, "rb").read()
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{name}"', "X-Content-Type-Options": "nosniff"})


def _source_category(e) -> str:
    t = (e.get("title") or "").lower()
    if "code of practice" in t or "code of good practice" in t:
        return "Code / guideline"
    if "gazette" in t:
        return "Gazette"
    if "announcement" in t:
        return "Announcement"
    if "zacc" in t or "judgment" in t or "van wyk" in t:
        return "Judgment"
    return "Act"


@router.get("/app/sources", response_class=HTMLResponse)
def sources_page(req: Request):
    mode = _mode(req)
    try:
        reg = json.load(open("data/sources/registry.json"))
        _sq = (req.query_params.get("q") or "").lower()
        rows = ""
        for e in reg.get("entries", []):
            if _sq and _sq not in (e.get("title", "") + e.get("instrument", "")).lower():
                continue
            vf = e.get("verification") or {}
            url = (f'<a href="{esc(e.get("official_url"))}" rel="noopener">Official source ↗</a>'
                   if e.get("official_url") else "—")
            if e.get("file"):
                url += f'<br><a href="/app/sources/view?file={esc(e["file"])}">View local copy</a>'
            deps = ", ".join(e.get("dependent_rules") or []) or "—"
            src_status = str(e.get("status") or "").lower()
            src_cls = "st-ok" if src_status == "verified" else "st-warn" if src_status in ("unverified", "partial", "pending") else "st-mut"
            rows += (f"<tr><td><strong>{esc(e.get('title'))}</strong><br><span class='hint'>{esc(_source_category(e))} · {esc(e.get('instrument'))}</span></td>"
                     f"<td>{url}</td><td class='num-cell'>{esc(e.get('pages') or '—')}</td>"
                     f"<td><span class='badge {src_cls}'>{esc(e.get('status'))}</span><br><span class='hint'>{esc(deps)}</span></td>"
                     f"<td>{esc(e.get('outstanding'))}<details><summary>Verification detail &amp; integrity</summary>"
                     f"<dl class='dl-list'><dt>Provenance</dt><dd>{esc(vf.get('provenance'))}</dd>"
                     f"<dt>File integrity</dt><dd>{esc(vf.get('file_integrity'))}</dd>"
                     f"<dt>Text extraction</dt><dd>{esc(vf.get('text_extraction'))}</dd>"
                     f"<dt>Effective dates</dt><dd>{esc(vf.get('effective_dates'))}</dd>"
                     f"<dt>Rule implementation</dt><dd>{esc(vf.get('rule_implementation'))}</dd>"
                     f"<dt>Legal review</dt><dd>{esc(vf.get('legal_review'))}</dd>"
                     f"<dt>Practitioner validated</dt><dd>{esc(vf.get('practitioner_validated'))}</dd>"
                     f"<dt>SHA-256</dt><dd><code class='mono num'>{esc(e.get('sha256') or 'not held locally')}</code></dd></dl></details></td></tr>")
    except Exception:
        rows = "<tr><td colspan='5'>Source registry not available.</td></tr>"
    return _page("Legal source library", f"""<div class="docket-head"><div class="eyebrow">Evidence Docket · Source Registry</div><h1>Legal source library</h1>
<p>Source provenance, page verification, effective dates and rule implementation are separate checks.
Some results are unavailable or tentative. The prototype also runs technical checks on synthetic data.
No interpretation has practitioner approval.</p></div>
<div class="card"><form class="filter-bar" method="get" action="/app/sources"><div><label for="sq">Search sources</label>
<input id="sq" name="q" type="search" value="{esc(req.query_params.get('q') or '')}" placeholder="e.g. minimum wage, dismissal"></div>
<div><button class="btn teal" type="submit">Search</button></div></form></div>
<div class="table-wrap panel-gap"><table><thead><tr><th>Document</th><th>Official source</th><th>Pages</th><th>Status &amp; dependent rules</th><th>Outstanding verification</th></tr></thead><tbody>{rows}</tbody></table></div>
<p class="hint">Local files are stored under <code>data/sources/</code> on this device and are never uploaded anywhere.</p>""", "sources", mode)


@router.get("/app/settings", response_class=HTMLResponse)
def settings_page(req: Request):
    mode = _mode(req); v = _vault("real")
    unlocked = _ok(v)
    return _page("Settings & privacy", f"""<div class="docket-head"><div class="eyebrow">Evidence Docket · Governance &amp; Vault</div><h1>Settings &amp; privacy</h1>
<div class="docket-meta"><span class="badge {'st-ok' if unlocked else 'st-warn'}">Personal vault: {'unlocked' if unlocked else 'locked'}</span><span class="badge st-mut">Synthetic data only</span></div></div>
<div class="card"><h2>Personal vault (synthetic data only)</h2>
<p>Status: <strong>{'unlocked' if unlocked else 'locked'}</strong>.</p>
<p><strong>Synthetic data only, even after unlocking.</strong> Never enter real employee data.
One local user only. Anyone using the open app can see sensitive cases. No role-based access controls.</p>
<p>Locking blocks personal case decryption across the app. It cannot hide pages already displayed.
AES-GCM protects stored case payloads (including tasks and drafts), assessments and evidence originals.</p>
<p>Plaintext metadata includes IDs, workspace, case type, status, sensitivity, timestamps, evidence hashes,
sizes, type and page count, rule and version fields, audit actions and record links. Database readers can
see this information even while the vault is locked.</p>
<div class="notice"><strong>Password loss is irreversible.</strong> There is no recovery, reset or backdoor: a forgotten
vault password means encrypted records cannot be opened. Use a password manager and keep an encrypted backup.</div>
{('<form method="post" action="/app/settings/create"><div class="formgrid"><div><label for="new_password">New vault password</label><input id="new_password" name="new_password" type="password" required autocomplete="new-password"></div>'
  '<div><label for="confirm_password">Confirm password</label><input id="confirm_password" name="confirm_password" type="password" required autocomplete="new-password"></div></div>'
  '<div class="action-bar"><button class="btn" type="submit">Create vault</button></div></form>') if not v.get_meta("vault_salt_hex") else
  ('<form method="post" action="/app/settings/unlock"><label for="password">Vault password</label><input id="password" name="password" type="password" required autocomplete="current-password">'
   '<div class="action-bar"><button class="btn" type="submit">Unlock vault</button></div></form>')}
<form method="post" action="/app/settings/lock"><div class="action-bar"><button class="btn ghost" type="submit">Lock vault</button></div></form></div>
<div class="card panel-gap"><h2>Demonstration data (isolated)</h2>
<p>The separate demo database opens automatically with a built-in password. Reset deletes its cases and audit history.</p>
<div class="action-bar"><a class="btn teal" href="/app?demo=1">Open demo workspace</a>
<form method="post" action="/app/settings/demo-reset"><button class="btn ghost" type="submit">Reset demo data</button></form></div></div>
<div class="card panel-gap"><h2>Encrypted backup</h2>
<p>Download copies the personal database file, even while locked. Avoid concurrent changes.
Keep both passwords. Validation checks a temporary copy and discards it. This screen cannot recover a password or install a backup.</p>
<form method="post" action="/app/settings/backup"><label for="backup_password">Backup password</label>
<input id="backup_password" name="backup_password" type="password" required>
<div class="action-bar"><button class="btn" type="submit">Download encrypted backup</button></div></form>
<form method="post" enctype="multipart/form-data" action="/app/settings/restore-validated"><div class="formgrid">
<div><label for="backup_file">Backup to validate (temporary copy only)</label><input id="backup_file" name="backup_file" type="file" required></div>
<div><label for="restore_password">Backup password</label><input id="restore_password" name="restore_password" type="password" required></div></div>
<div class="action-bar"><button class="btn ghost" type="submit">Validate restore file</button></div></form></div>
<div class="card panel-gap"><h2>Privacy notes</h2>
<p>Since Milestone 2, the local app records case creation, stored assessments and reassessments,
corrections, evidence additions, task additions and toggles, closure and reopening. No backfill or verified user identity.
Reads, drafts, exports and failed attempts are outside this log. Hash checks can reveal edits but cannot prevent rewriting.</p>
<p>Guided answers travel in POST bodies. Browsers may retain them. Document and bundle exports are unencrypted.
No POPIA certification. See docs/SECURITY_SUMMARY.md for limits.</p></div>""", "settings", mode)


@router.post("/app/settings/create", response_class=HTMLResponse)
async def create_vault_page(req: Request):
    f = await _form(req)
    v = _vault("real")
    if v.get_meta("vault_salt_hex"):
        return _err("Settings", "A vault already exists — use Unlock instead of Create.", "settings", "real")
    if (f.get("new_password") or "") != (f.get("confirm_password") or ""):
        return _err("Settings", "Passwords do not match. Nothing was created.", "settings", "real")
    if len(f.get("new_password") or "") < 8:
        return _err("Settings", "Password is too short (minimum 8 characters). Nothing was created.", "settings", "real")
    try:
        v.unlock(f.get("new_password") or "")
    except Exception as e:
        return _err("Settings", f"Could not create vault: {e}", "settings", "real")
    from fastapi.responses import RedirectResponse
    return RedirectResponse("/app", status_code=303)


@router.post("/app/settings/unlock", response_class=HTMLResponse)
async def unlock_page(req: Request):
    f = await _form(req)
    try:
        _vault("real").unlock(f.get("password") or "")
    except Exception as e:
        return _err("Settings", f"Could not unlock: {e}", "settings", "real")
    from fastapi.responses import RedirectResponse
    return RedirectResponse("/app", status_code=303)


@router.post("/app/settings/lock", response_class=HTMLResponse)
async def lock_page(req: Request):
    _vault("real").lock()
    from fastapi.responses import RedirectResponse
    return RedirectResponse("/app/settings", status_code=303)


@router.post("/app/settings/demo-reset", response_class=HTMLResponse)
async def demo_reset(req: Request):
    p = _paths("demo")
    v = _vaults.pop(p, None)
    if v:
        try: v.lock()
        except Exception: pass
    _stores.pop(p, None)
    for suffix in ("", "-wal", "-shm", "-journal"):
        try: os.remove(p + suffix)
        except FileNotFoundError: pass
    from fastapi.responses import RedirectResponse
    return RedirectResponse("/app?demo=1", status_code=303)


@router.post("/app/settings/backup", response_class=HTMLResponse)
async def backup_page(req: Request):
    f = await _form(req)
    v = _vault("real")
    with tempfile.TemporaryDirectory() as td:
        dest = os.path.join(td, "backup.ls")
        v.export_encrypted(dest, f.get("backup_password") or "")
        data = open(dest, "rb").read()
    return Response(data, media_type="application/octet-stream",
                    headers={"Content-Disposition": 'attachment; filename="labourshield-backup.enc"'})


@router.post("/app/settings/restore-validated", response_class=HTMLResponse)
async def restore_page(req: Request):
    form = await req.form()
    upload = form.get("backup_file"); pw = str(form.get("restore_password") or "")
    if not isinstance(upload, UploadFile):
        return _err("Settings", "No backup file received.", "settings", "real")
    with tempfile.TemporaryDirectory() as td:
        src = os.path.join(td, "in.enc"); dst = os.path.join(td, "validated.db")
        open(src, "wb").write(await upload.read())
        try:
            _vault("real").restore_encrypted(src, pw, dst)
            size = os.path.getsize(dst)
        except Exception as e:
            return _err("Settings", f"Restore validation failed (live vault untouched): {e}", "settings", "real")
    return _page("Restore validated", f'<div class="docket-head"><div class="eyebrow">Evidence Docket · Governance &amp; Vault</div><h1>Settings &amp; privacy</h1></div><div class="okbox">Backup validated successfully '
                 f'({size} bytes decrypted and hash-checked). The temporary copy was discarded. Your live vault is unchanged.</div>'
                 f'<div class="action-bar"><a class="btn ghost" href="/app/settings">Back to Settings</a></div>', "settings", "real")
