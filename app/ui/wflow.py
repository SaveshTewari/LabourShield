"""Phase 4 adaptive guided workflows (single agent).

Deterministic decision-tree over existing engines. State travels in a hidden
POST field (base64 JSON, readable by the browser) — guided assessments are UNSAVED until the user
explicitly chooses "Save as a case", which persists through the encrypted
vault (demo vault auto-unlocked; personal vault must be unlocked in Settings).
No LLM, no network, no new legal rules.
"""
from __future__ import annotations

import base64
import json
import secrets
from time import monotonic
from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.ui.theme import esc
from app.ui.workspace import (
    CCMA_FORM711_NOTE,
    CONTRACT_SCOPE_BANNER,
    DISMISSAL_SCOPE_BANNER,
    GRIEVANCE_HELP,
    WAGE_FIELDS,
    grievance_origin_ok,
)
from app.modules.grievances.grievances import check_grievance_input
from app.modules.pay.sources import wage_finding, working_time_findings
from app.rules import pay as pay_rules
from app.modules.incidents.incidents import assess_incident
from app.modules.challenge.challenge import challenge as challenge_case
from app.modules.contracts.audit import audit_contract
from app.modules.ingest.extract import extract as ingest_extract
from app.ui import case_facts

router = APIRouter(prefix="/guided/journey", tags=["guided-workflows"])


def _q(qid, label, typ="text", why="", options=None, when=None, evidence=""):
    return {"id": qid, "label": label, "type": typ, "why": why, "options": options or [],
            "when": when, "evidence": evidence}


YN = [("yes", "Yes"), ("no", "No")]
QUESTIONS = {
    "perspective": _q("perspective", "Who is this for?", "select", "Wording and next steps differ for employees and employers.",
                      [("employee", "I am an employee"), ("employer", "I am an employer / manager"),
                       ("practitioner", "I am an HR / labour practitioner"), ("helper", "I am helping someone else")]),
    # pay
    **{key: _q(key, label, "select" if typ.startswith("select:") else typ, hint,
               [(v, v.replace("_", " ")) for v in typ[7:].split("|")] if typ.startswith("select:") else [])
       for key, label, typ, hint in WAGE_FIELDS},
    "pay_amount": _q("pay_amount", "What is the pay amount (in Rand)?", "number", "Needed to compare pay with the legal minimum for the category and date.", evidence="Payslip or payment record"),
    "pay_basis": _q("pay_basis", "How is that amount calculated?", "select", "Monthly pay needs your ordinary hours per week for a supported hourly conversion.", [("hourly", "Per hour"), ("weekly", "Per week"), ("monthly", "Per month")]),
    "worker_category": _q("worker_category", "Which description best fits the work?", "select", "Different categories have different verified minimums (e.g. EPWP). If unsure, choose “I don't know” — we will not assume.", [("standard", "Standard employee"), ("farm", "Farm worker"), ("domestic", "Domestic worker"), ("epwp", "EPWP programme"), ("learnership", "Learnership")]),
    "annual_earnings": _q("annual_earnings", "What is the annual earnings amount (if known)?", "number", pay_rules.EARNINGS_HINT),
    "earnings_basis": _q("earnings_basis", "What does the annual amount represent?", "select", pay_rules.EARNINGS_HINT,
                         [("statutory", "Confirmed statutory earnings"), ("gross", "Gross pay or cost-to-company")]),
    "hours_scope": _q("hours_scope", "Do the standard hours rules otherwise apply?", "select", pay_rules.SCOPE_HINT,
                      [("standard", "Standard limits"), ("exception_or_variation", "Possible exception or variation")]),
    "ordinary_hours_per_week": _q("ordinary_hours_per_week", "Ordinary hours per week (excluding overtime)", "number", "Where applicable, BCEA s9 normally caps ordinary hours at 45/week, and the daily limit depends on days worked.", evidence="Roster / timesheets"),
    "ordinary_hours_per_day": _q("ordinary_hours_per_day", "Ordinary hours on the longest day (if known)", "number", "Needed for the daily-limit check."),
    "days_per_week": _q("days_per_week", "Days worked per week", "number", "Default where applicable, 5 or fewer days: max 9 ordinary hours/day. More than 5: max 8/day."),
    "assessment_date": _q("assessment_date", "Date of the pay period to check", "date", "The national minimum wage changed on 1 March 2026 — the date decides which rate applies."),
    # dismissal / warning
    "dismissal_ground": _q("dismissal_ground", "What is the stated or suspected reason (ground) for dismissal?", "select",
                           "This checklist screens misconduct procedure only. Incapacity (including poor performance, ill-health, injury or probation), operational-requirements retrenchment (s189/s189A), and other or disputed grounds (including potential s187 automatically unfair dismissal) follow different rules and require qualified review.",
                           [("misconduct", "Misconduct"),
                            ("incapacity", "Incapacity (poor performance / ill-health / injury / probation)"),
                            ("operational_requirements", "Operational requirements / retrenchment (s189 / s189A)"),
                            ("other_or_disputed", "Other or disputed ground (incl. possible s187 / constructive)")]),
    "dismissal_date": _q("dismissal_date", "Date of dismissal (if it happened)", "date", "Starts the 30-day statutory referral period (LRA s191); disputed dates go to manual review."),
    "notified": _q("notified", "Were you/the employee told the allegations in writing before the decision?", "select", "Code of Practice item 11(4)(a): usually notified, preferably in writing.", YN),
    "opportunity": _q("opportunity", "Was there a reasonable opportunity to respond before the decision?", "select", "Item 11(2): a fair procedure gives an adequate opportunity to respond.", YN),
    "representation": _q("representation", "Was a fellow employee or union representative allowed to assist?", "select", "Item 11(4)(c).", YN),
    "language": _q("language", "Could the employee use a language they are comfortable with?", "select", "Item 11(4)(d), where reasonably possible.", YN),
    "investigation": _q("investigation", "Was there an investigation or enquiry before the decision?", "select", "Item 11(3): need not be formal, but should fit the circumstances.", YN),
    "independent_dm": _q("independent_dm", "Was the decision-maker someone other than the accuser/investigator?", "select", "Record-keeping fairness point: separates accuser from decision-maker.", YN),
    "sanction_consideration": _q("sanction_consideration", "Were sanction factors and consistency recorded as considered before the decision?", "select",
                                 "Code items 9-10: record whether sanction proportionality factors (such as rule importance, harm and service record) and consistency were considered. This tool never recommends a sanction or judges guilt.", YN),
    "exceptional_circumstances": _q("exceptional_circumstances", "Were exceptional circumstances claimed for departing from standard steps?", "select",
                                    "Code item 11(6): departure from guidelines may have to be justified if referred. Routine operational busyness does not automatically excuse omitting fairness steps.", YN),
    "referral_type": _q("referral_type", "What kind of dispute is it?", "select", "Dismissal referrals have a 30-day statutory period; unfair labour practices 90 days (LRA s191).", [("dismissal", "Dismissal"), ("unfair_labour_practice", "Unfair labour practice")]),
    "trigger_disputed": _q("trigger_disputed", "Is the trigger/dismissal date disputed or uncertain?", "select", "Disputed anchors are never used to compute a deadline — they go to manual review.", YN),
    "service_date": _q("service_date", "Date the notice/letter was received", "date", "Proof of service matters; missing service evidence is flagged."),
    # incident
    "allegation": _q("allegation", "What happened, in plain words?", "textarea", "Recorded as an allegation — your words are a note, not proof.", evidence="Incident notes, messages"),
    "policy_version": _q("policy_version", "Any policy or rule version involved?", "text", "Findings are checked against the version in force at the time."),
    "response_obtained": _q("response_obtained", "Has the employee's response been obtained?", "select", "A missing response is missing information — never treated as agreement, refusal or guilt.", YN),
    "employee_response": _q("employee_response", "Employee response (as given)", "textarea", "Recorded verbatim as supplied.", when=("response_obtained", "yes")),
    "witnesses": _q("witnesses", "Witness references (comma-separated, no ID numbers)", "text", "Independent accounts help test one-sided records."),
    "evidence_links": _q("evidence_links", "Evidence references (comma-separated)", "text", "Say what each item is; statements alone are not proof."),
    # grievance / harassment
    "grievance_category": _q("grievance_category", "Category", "select", "Harassment and discrimination escalate immediately to qualified help.", [("harassment", "Harassment"), ("discrimination", "Discrimination"), ("general", "General grievance"), ("bullying", "Bullying"), ("unfair_treatment", "Unfair treatment"), ("other", "Other")]),
    "immediate_safety": _q("immediate_safety", "Is anyone currently unsafe?", "select", "Safety comes first: if yes, contact emergency services / qualified help now.", YN),
    "complainant_ref": _q("complainant_ref", "Your reference (e.g. EMP-002 — no ID numbers)", "text", "Use fictional references. The sensitive flag does not limit access."),
    "respondent_ref": _q("respondent_ref", "Other person's reference (if any)", "text", ""),
    "conflict": _q("conflict", "Conflict of interest — who should NOT handle this?", "text", "Recorded so handling can be re-routed to an independent person."),
    "outcome_wanted": _q("outcome_wanted", "What outcome are you hoping for?", "text", "Helps frame next steps; no outcome is promised by this tool."),
    "description": _q("description", "Describe what happened", "textarea", "Your account is recorded as supplied; it is not investigated by this tool.", evidence="Any contemporaneous notes (kept privately)"),
    # contract
    "contract_text": _q("contract_text", "Paste the contract/policy text to check", "textarea", "Clause candidates are located by paragraph. Uploads in the professional workspace support PDF/DOCX.", evidence="The signed contract/policy"),
    "contract_date": _q("contract_date", "Date of that document (if known)", "text", "Helps identify the applicable version."),
    # case review / actions (honest manual journeys)
    "case_title": _q("case_title", "Title or reference of the matter", "text", "Used only to label your saved case."),
    "focus": _q("focus", "What needs attention today?", "textarea", "Turns into a personal action list below."),
    "forum": _q("forum", "Forum (where the dispute belongs)", "select", "CCMA unless a bargaining council covers the sector. Unsure goes to manual review.", [("ccma", "CCMA"), ("bargaining_council", "Bargaining council"), ("unknown", "I don't know")]),
}

JOURNEYS = {
    "underpaid": {"title": "I think I am being underpaid", "employer_title": "Check pay against the minimum wage",
                  "steps": [["pay_amount", "pay_basis"], ["worker_category"], [*[k for k, *_ in WAGE_FIELDS], "ordinary_hours_per_week", "days_per_week", "assessment_date", "ordinary_hours_per_day", "annual_earnings", "earnings_basis", "hours_scope"]],
                  "kind": "pay", "template": "pay_assessment_summary"},
    "excessive_hours": {"title": "I work excessive hours", "employer_title": "Check working hours",
                  "steps": [["ordinary_hours_per_week", "ordinary_hours_per_day", "days_per_week"], ["worker_category", "annual_earnings", "earnings_basis", "hours_scope", "assessment_date"]],
                  "kind": "pay", "template": "pay_assessment_summary"},
    "dismissed": {"title": "I have been dismissed", "employer_title": "Review a dismissal procedure",
                  "steps": [["dismissal_ground", "dismissal_date"], ["notified", "opportunity", "representation"], ["language", "investigation", "independent_dm", "sanction_consideration", "exceptional_circumstances"], ["referral_type", "trigger_disputed", "service_date"]],
                  "kind": "misconduct", "template": "dispute_preparation_summary"},
    "warning": {"title": "I received a disciplinary warning", "employer_title": "Record / review a disciplinary matter",
                  "steps": [["allegation", "policy_version"], ["response_obtained", "employee_response"], ["witnesses", "evidence_links"]],
                  "kind": "incident", "template": "incident_record"},
    "harassment": {"title": "I am experiencing harassment or unfair treatment", "employer_title": "Handle a harassment / sensitive grievance",
                  "steps": [["immediate_safety"], ["grievance_category", "description"], ["complainant_ref", "conflict"]],
                  "kind": "grievance", "template": "grievance_escalation_note", "sensitive": True},
    "contract_help": {"title": "I need help understanding my contract", "employer_title": "Review an employment contract",
                  "steps": [["contract_text"], ["contract_date"]],
                  "kind": "contract", "template": "contract_review_summary"},
    "grievance_raise": {"title": "I want to raise a grievance", "employer_title": "Handle an employee grievance",
                  "steps": [["grievance_category", "description"], ["outcome_wanted"], ["complainant_ref", "respondent_ref", "conflict"]],
                  "kind": "grievance", "template": "grievance_acknowledgement", "sensitive": True},
    "ccma_prep": {"title": "I need help preparing for a CCMA dispute", "employer_title": "Prepare for a labour dispute",
                  "steps": [["forum", "referral_type"], ["dismissal_date", "trigger_disputed"], ["service_date"]],
                  "kind": "ccma", "template": "dispute_preparation_summary"},
    "review_case": {"title": "Review an existing case", "employer_title": "Review an existing case",
                  "steps": [["case_title"], ["focus"]],
                  "kind": "incident", "template": "incident_record", "manual_only": True},
    "todays_actions": {"title": "Identify today's actions", "employer_title": "Identify outstanding actions",
                  "steps": [["focus"]],
                  "kind": "incident", "template": "meeting_preparation_checklist", "manual_only": True},
}

EVIDENCE = {
    "pay": ["Payslip or payment proof", "Roster/timesheets showing ordinary hours", "Contract showing pay basis and category"],
    "misconduct": ["Written allegations/notice", "Record of response opportunity and representations", "Investigation notes"],
    "incident": ["Contemporaneous incident notes", "Employee response (or record that it was requested)", "Relevant roster/messages"],
    "grievance": ["Your own contemporaneous notes (kept privately)", "Any messages/documents you choose to share with your adviser"],
    "contract": ["Signed contract / policy version", "Any amendments"],
    "ccma": ["The notice/letter received", "Proof of service dates", "Dismissal letter"],
}


def _visible(q, answers):
    if not q["when"]:
        return True
    k, v = q["when"]
    return answers.get(k) == v


def _steps_for(jid, answers):
    steps = []
    for step in JOURNEYS[jid]["steps"]:
        visible = [QUESTIONS[q] for q in step if _visible(QUESTIONS[q], answers)]
        if visible:
            steps.append(visible)
    return steps


# Freshness of rendered forms, not authentication. No server-side answer cache.
_PROCESS = secrets.token_hex(16)
_FORM_LIFETIME = 30 * 60


def _encode(jid, state) -> str:
    envelope = {"journey": jid, "process": _PROCESS, "started": monotonic(), **state}
    return base64.urlsafe_b64encode(json.dumps(envelope).encode()).decode()


def _unique_answers(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Repeated journey answer.")
    return fields


def _decode(jid, encoded):
    try:
        raw = base64.b64decode(encoded, altchars=b"-_", validate=True)
        state = json.loads(raw, object_pairs_hook=_unique_answers)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Invalid journey form. Start again.") from exc
    if not isinstance(state, dict) or not isinstance(state.get("answers"), dict):
        raise ValueError("Missing journey answers. Start again.")
    # Legacy direct POSTs supply answers without any rendered-form metadata.
    if state.keys() - {"perspective", "answers"}:
        started = state.get("started")
        now = monotonic()
        if (state.get("journey") != jid or state.get("process") != _PROCESS
                or type(started) not in (float, int) or not now - _FORM_LIFETIME < started <= now):
            raise ValueError("Journey expired or invalid. Start again.")
    if not isinstance(state.get("perspective", ""), str) or not all(
            isinstance(value, str) for value in state["answers"].values()):
        raise ValueError("Invalid journey values.")
    return state


def _grievance_help(jid):
    return GRIEVANCE_HELP if JOURNEYS[jid]["kind"] == "grievance" else ""


def _journey_banner(jid):
    if JOURNEYS[jid]["kind"] == "grievance":
        return GRIEVANCE_HELP
    if jid == "dismissed":
        return DISMISSAL_SCOPE_BANNER + CCMA_FORM711_NOTE
    if jid == "ccma_prep":
        return CCMA_FORM711_NOTE
    if jid == "contract_help":
        return CONTRACT_SCOPE_BANNER
    return ""


def _check_grievance_state(jid, state):
    # Even valid-looking hidden POST state is caller-controlled. Check it before
    # rendering a previous step, review or result, and again on direct save.
    if state.keys() - {"answers", "perspective", "journey", "process", "started"}:
        raise ValueError("Unexpected journey fields.")
    if state.get("perspective", "employee") not in dict(QUESTIONS["perspective"]["options"]):
        raise ValueError("Invalid perspective.")
    allowed = {key for step in JOURNEYS[jid]["steps"] for key in step}
    answers = state["answers"]
    if answers.keys() - allowed - {"perspective"}:
        raise ValueError("Unexpected grievance answer.")
    for key, value in answers.items():
        question = QUESTIONS[key]
        if (question["type"] == "select" and value not in case_facts.UNRECORDED
                and value not in dict(question["options"])):
            raise ValueError("Invalid choice.")
    check_grievance_input(answers)


def _theme_next_path() -> str:
    from urllib.parse import urlsplit
    from app.ui.theme import get_theme_next

    raw = get_theme_next() or "/guided"
    path = urlsplit(raw).path.rstrip("/")
    if path.startswith("/guided/journey/"):
        if path.endswith("/save"):
            path = path[:-5]
        jid = path[len("/guided/journey/"):]
        return f"/guided/journey/{jid}" if jid in JOURNEYS else "/guided"
    return raw if path.startswith("/guided") else "/guided"


def _layout(title, body):
    from app.ui.theme import CSS, ICONS, html_theme_attr, theme_switcher_html
    wf_css = (
        ".wf-main{max-width:980px;margin:0 auto;padding:1.35rem 1.4rem 2rem}"
        ".wf-head{background:var(--card);border:1px solid var(--line);border-top:3px solid var(--frame-bd);border-radius:2px;padding:1.05rem 1.25rem;margin:.9rem 0 1rem}"
        ".wf-head h1{margin:.2rem 0 .45rem;font-size:1.72rem;line-height:1.22}"
        ".wf-meta{display:flex;flex-wrap:wrap;align-items:center;gap:.45rem 1rem;margin:0 0 .6rem;font-size:.9rem;color:var(--mut)}"
        ".wf-progress{height:10px;background:var(--surface-alt);border:1px solid var(--line-strong);border-radius:2px;overflow:hidden}"
        ".wf-progress .bar{height:10px;background:var(--teal);border-radius:0}"
        ".wf-step-card{padding:1.15rem 1.25rem;margin:1rem 0}"
        ".wf-field{padding:0 0 1.05rem;margin:0 0 1.05rem;border-bottom:1px solid var(--line)}"
        ".wf-field:last-child{padding-bottom:.1rem;margin-bottom:0;border-bottom:0}"
        ".wf-field>label{margin-top:0;font-size:1.02rem}"
        ".wf-field input[type=\"number\"],.wf-field input[type=\"date\"]{font-variant-numeric:tabular-nums}"
        ".wf-why{margin:.15rem 0 .45rem}"
        ".wf-ev{margin:.4rem 0 0;padding:.35rem .6rem;background:var(--surface-alt);border-left:3px solid var(--line-strong);border-radius:2px}"
        ".wf-unknown-row{display:flex;flex-wrap:wrap;gap:.55rem 1rem;margin:.55rem 0 0;padding:.45rem .65rem;background:var(--surface-alt);border:1px solid var(--line-strong);border-radius:2px}"
        ".wf-unknown-row label.check{margin:0;font-size:.92rem;font-weight:600;color:var(--heading);align-items:center}"
        ".wf-actions{display:flex;flex-wrap:wrap;gap:.75rem;align-items:center;margin:1.1rem 0 0}"
        ".wf-review-card{padding:0;overflow-x:auto;margin:1rem 0;border-top:3px solid var(--frame-bd)}"
        ".wf-review-table{border:0;margin:0}"
        ".wf-review-table th,.wf-review-table td{border-left:0;border-right:0;padding:.65rem .85rem}"
        ".wf-review-table thead th{border-top:0;border-bottom:1.5px solid var(--line-strong)}"
        ".wf-review-table tbody th{background:transparent;color:var(--heading);text-transform:none;letter-spacing:0;font-size:.93rem;font-weight:700;width:44%}"
        ".wf-review-table td.wf-ans{font-variant-numeric:tabular-nums;overflow-wrap:anywhere}"
        ".wf-review-table td.wf-ans-missing{color:var(--warn);font-weight:600}"
        ".wf-review-table td.wf-ans .badge{margin-left:.45rem;vertical-align:middle}"
        ".wf-review-table td.wf-edit-col{width:1%;white-space:nowrap;text-align:right}"
        ".wf-change-btn{padding:.3rem .65rem;font-size:.84rem;min-height:0}"
        ".wf-finding{border:1px solid var(--line-strong);border-left:4px solid var(--line-strong);border-radius:2px;background:var(--card);padding:.75rem 1.05rem .85rem;margin:.8rem 0}"
        ".wf-finding-band{display:flex;flex-wrap:wrap;align-items:center;gap:.45rem;margin:0 0 .45rem}"
        ".wf-finding details{border:0;border-radius:0;background:transparent;padding:0;margin:0}"
        ".wf-finding summary{list-style:revert;color:var(--heading);font-size:.98rem;cursor:pointer}"
        ".wf-finding summary strong{font-family:ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,\"Liberation Mono\",monospace;font-size:.86rem}"
        ".wf-finding p{margin:.5rem 0 0}"
        ".wf-finding-next{margin:.6rem 0 0;padding:.45rem .7rem;background:var(--surface-alt);border-left:3px solid var(--teal);border-radius:2px;font-size:.93rem}"
        ".wf-finding-meta{margin-top:.65rem;padding-top:.5rem;border-top:1px solid var(--line);font-size:.84rem;color:var(--mut);overflow-wrap:anywhere;font-variant-numeric:tabular-nums}"
        ".wf-st-warn{border-left-color:var(--warn-bd)}"
        ".wf-st-bad{border-left-color:var(--bad-bd)}"
        ".wf-st-copper{border-left-color:var(--copper-bd)}"
        ".wf-st-teal{border-left-color:var(--teal)}"
        ".wf-st-mut{border-left-color:var(--input-border)}"
        ".wf-missing-box{border-left:4px solid var(--warn-bd);background:var(--warn-bg);border-color:var(--warn-bd);margin:.8rem 0}"
        ".wf-missing-box.is-clear{border-left-color:var(--input-border);background:var(--surface-alt);border-color:var(--line-strong)}"
        ".wf-checklist-card ul{margin:.4rem 0 0;padding-left:1.25rem}.wf-checklist-card li{margin:.3rem 0}"
        ".wf-save-card{border-top:3px solid var(--teal);margin:1rem 0}"
        ".wf-save-card label{margin-top:.25rem}"
        ".wf-notice-badge{margin-right:.45rem}"
        "@media(max-width:640px){.wf-main{padding:1rem}.wf-head{padding:.9rem 1rem}.wf-head h1{font-size:1.45rem}.wf-step-card{padding:.95rem 1rem}}"
        "@media print{.wf-head,.wf-step-card,.wf-review-card,.wf-finding,.wf-missing-box,.wf-checklist-card,.wf-save-card{background:#fff;color:#111;border-color:#555;break-inside:avoid}.wf-progress,.wf-change-btn{display:none}}"
    )
    return f"""<!doctype html><html lang="en"{html_theme_attr()}><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{esc(title)} — Labour Shield guided</title>
<style>{CSS}{wf_css}</style></head><body><a class="skip" href="#main">Skip to main content</a>
<header class="topbar"><a class="brand" href="/">{ICONS['shield']} Labour Shield <small>Guided mode</small></a>
<nav aria-label="Modes"><a href="/guided">Guided home</a><a href="/guided/pay">Pay check</a><a href="/app">Professional workspace</a></nav></header>
<main class="main wf-main" id="main">
<p class="notice" role="note">Synthetic data only, even after unlocking. No role-based access controls.
Anyone using an open workspace can see its grievances.</p>{body}
<footer class="footer"><div>Guided assessments are <strong>unsaved</strong> until you choose “Save as a case”. Forms expire after 30 minutes or restart. Your browser may retain answers. Saved case payloads are encrypted. Metadata is visible. Professional legal validation is outstanding. This tool does not decide rights, guilt or sanctions, and is not legal advice.</div>{theme_switcher_html(_theme_next_path())}</footer>
</main></body></html>"""


def _render_step(jid, state, step_idx, error=""):
    answers = state.get("answers", {})
    perspective = state.get("perspective", "employee")
    steps = _steps_for(jid, answers)
    total = len(steps) + 2  # + review + result
    journey = JOURNEYS[jid]
    title = journey.get("employer_title") if perspective in ("employer", "practitioner") else journey["title"]
    if step_idx >= len(steps):
        # Review step
        def _ans_cell(raw):
            if raw == "na":
                return f'<td class="wf-ans wf-ans-missing">{esc(raw)} <span class="badge st-mut">Not applicable</span></td>'
            if raw in ("unknown", "", None):
                return f'<td class="wf-ans wf-ans-missing">{esc(raw if raw is not None else "unknown")} <span class="badge st-warn">Unknown</span></td>'
            return f'<td class="wf-ans">{esc(raw)}</td>'
        rows = "".join(f'<tr><th>{esc(QUESTIONS[q]["label"])}</th>{_ans_cell(answers.get(q, "unknown"))}'
                       f'<td class="wf-edit-col"><button class="btn ghost wf-change-btn" type="submit" name="action" value="change:{i}">Change</button></td></tr>'
                       for i, visible in enumerate(steps) for q in [x["id"] for x in visible])
        pct = round(100 * (len(steps) + 1) / total)
        body = f"""<section class="wf-head">
<p class="eyebrow">Guided journey · Review answers</p>
<h1>{esc(title)} — review your answers</h1>
<div class="wf-meta"><span class="badge st-teal">Perspective: {esc(perspective)}</span><span class="num">Step {len(steps)+1} of {total}</span></div>
<div class="bar-track wf-progress" role="progressbar" aria-valuenow="{len(steps)+1}" aria-valuemax="{total}"><div class="bar" style="width:{pct}%"></div></div>
</section>
<div class="notice">Progress: Step {len(steps)+1} of {total} (review). Correct anything below, then run the check.
Unknown answers stay unknown — they are never treated as “no” or as compliant.</div>
<form method="post" action="/guided/journey/{jid}">
<div class="card wf-review-card"><table class="wf-review-table"><thead><tr><th>Question</th><th>Your answer</th><th></th></tr></thead><tbody>{rows}</tbody></table></div>
<input type="hidden" name="state" value="{esc(_encode(jid, state))}">
<input type="hidden" name="step" value="{step_idx}">
<div class="wf-actions"><button class="btn ghost" type="submit" name="action" value="back">← Back</button>
<button class="btn" type="submit" name="action" value="assess">Run assessment</button></div></form>"""
        return HTMLResponse(_layout(title, _journey_banner(jid) + body))
    visible = steps[step_idx]
    fields = ""
    for q in visible:
        qid = q["id"]; val = answers.get(qid, "")
        if val in ("unknown", "na"):
            val = ""
        why = f'<div class="hint wf-why">Why we ask: {esc(q["why"])}</div>' if q["why"] else ""
        ev = f'<div class="hint wf-ev">Evidence that helps: {esc(q["evidence"])}</div>' if q["evidence"] else ""
        if q["type"] == "select":
            opts = "".join(f'<option value="{esc(v)}"{" selected" if answers.get(qid) == v else ""}>{esc(lbl)}</option>' for v, lbl in q["options"])
            field = f'<select id="q_{qid}" name="{qid}"><option value="">I don\u2019t know</option>{opts}</select>'
        elif q["type"] == "textarea":
            field = f'<textarea id="q_{qid}" name="{qid}">{esc(val)}</textarea>'
        elif q["type"] == "number":
            field = f'<input id="q_{qid}" name="{qid}" type="number" step="any" value="{esc(val)}">'
        elif q["type"] == "date":
            field = f'<input id="q_{qid}" name="{qid}" type="date" value="{esc(val)}">'
        else:
            field = f'<input id="q_{qid}" name="{qid}" type="text" value="{esc(val)}">'
        checked_u = " checked" if answers.get(qid) == "unknown" else ""
        checked_na = " checked" if answers.get(qid) == "na" else ""
        fields += (f'<div class="field wf-field"><label for="q_{qid}">{esc(q["label"])}</label>{why}{field}{ev}'
                   f'<div class="wf-unknown-row">'
                   f'<label class="check"><input type="checkbox" name="{qid}__unknown" value="yes"{checked_u}> I don\u2019t know</label>'
                   f'<label class="check"><input type="checkbox" name="{qid}__na" value="yes"{checked_na}> Not applicable</label>'
                   f'</div></div>')
    err_html = f'<div class="err" role="alert">{esc(error)}</div>' if error else ""
    pct = round(100 * (step_idx + 1) / total)
    body = f"""<section class="wf-head">
<p class="eyebrow">Guided journey · Step {step_idx+1} of {total}</p>
<h1>{esc(title)}</h1>
<p class="wf-meta"><span class="badge st-teal">Perspective: <strong>{esc(perspective)}</strong></span> <span class="num">Progress: Step {step_idx+1} of {total}</span></p>
<div class="bar-track wf-progress" role="progressbar" aria-valuenow="{step_idx+1}" aria-valuemax="{total}"><div class="bar" style="width:{pct}%"></div></div>
</section>
{err_html}<form method="post" action="/guided/journey/{jid}"><input type="hidden" name="state" value="{esc(_encode(jid, state))}">
<input type="hidden" name="step" value="{step_idx}"><div class="card wf-step-card">{fields}</div>
<div class="wf-actions"><button class="btn ghost" type="submit" name="action" value="back"{" disabled" if step_idx == 0 else ""}>← Back</button>
<button class="btn" type="submit" name="action" value="next">Next →</button></div></form>"""
    return HTMLResponse(_layout(title, _journey_banner(jid) + body))


def _run_engine(jid, answers):
    def a(k):
        v = answers.get(k)
        return None if v in (None, "", "unknown", "na") else v
    findings = []
    if jid in ("underpaid", "excessive_hours"):
        if jid == "underpaid":
            findings.append(wage_finding({k: a(k) for k in answers}))
        findings.extend(working_time_findings({k: a(k) for k in answers}))
    elif jid in ("dismissed", "harassment", "grievance_raise", "ccma_prep"):
        run_answers = dict(answers)
        if jid == "dismissed" and not (run_answers.get("dismissal_ground") or "").strip():
            run_answers["dismissal_ground"] = "unknown"
        findings = case_facts.material_findings(JOURNEYS[jid]["kind"], run_answers)
    elif jid in ("warning", "review_case"):
        case = {"allegation": a("allegation"), "policy_version": a("policy_version"),
                "witnesses": [w.strip() for w in (a("witnesses") or "").split(",") if w.strip()],
                "evidence_links": [e.strip() for e in (a("evidence_links") or "").split(",") if e.strip()],
                "employee_response": a("employee_response")}
        findings += assess_incident(case)
        findings += challenge_case(case)
    elif jid == "contract_help":
        ex = ingest_extract((a("contract_text") or "").encode(), "text/plain")
        findings += audit_contract(ex, {})
        if ex.get("warnings"):
            findings.append({"rule_id": "contracts:extraction_warnings", "rule_version": "contracts/1", "status": "unknown",
                             "explanation_plain": "Extraction warnings: " + "; ".join(ex["warnings"]),
                             "source_refs": [], "inputs": {}, "missing": [], "conflicts": [], "remediation": None})
    elif jid == "todays_actions":
        findings.append({"rule_id": "actions:manual_list", "rule_version": "guided/1", "status": "manual_review",
                         "explanation_plain": "Your focus is recorded below as an action list. Persisted case tasks and dashboard counts live in the professional workspace (demo or your unlocked vault).",
                         "source_refs": [], "inputs": {"focus": a("focus") or ""}, "missing": [], "conflicts": [],
                         "remediation": "Open the professional dashboard to see outstanding tasks across cases."})
    return findings


def _findings_plain(findings):
    status_meta = {
        "supported_finding": ("st-bad", "wf-st-bad", "Supported finding"),
        "potential_concern": ("st-warn", "wf-st-warn", "Potential concern"),
        "no_issue_in_scope": ("st-teal", "wf-st-teal", "In scope checked"),
        "unknown": ("st-warn", "wf-st-warn", "Unknown — missing info"),
        "not_applicable": ("st-mut", "wf-st-mut", "Not applicable"),
        "unavailable": ("st-mut", "wf-st-mut", "Unsupported coverage"),
        "manual_review": ("st-copper", "wf-st-copper", "Human review required"),
    }
    out = ""
    for f in findings:
        st = f.get("status") or "unknown"
        badge_cls, card_cls, st_label = status_meta.get(st, ("st-mut", "wf-st-mut", st))
        refs = "; ".join(f"{r.get('source_id','')} {r.get('section','')} ({r.get('locator','')})" for r in (f.get("source_refs") or []))
        conflicts = f.get("conflicts") or []
        conflict_badge = ' <span class="badge st-bad">Contradiction flagged</span>' if conflicts else ""
        conflict_html = (
            f'<div class="err" role="alert"><span class="badge st-bad">Contradiction flagged</span> '
            f'{esc(", ".join(str(c) for c in conflicts))}</div>'
            if conflicts else ""
        )
        out += (f'<div class="wf-finding {card_cls}">'
                f'<div class="wf-finding-band"><span class="badge {badge_cls}">{esc(st_label)}</span>{conflict_badge}</div>'
                f'<details open><summary><strong>{esc(st)}</strong> — {esc(f.get("rule_id"))}</summary>'
                f'<p>{esc(f.get("explanation_plain"))}</p>'
                f'{conflict_html}'
                + (f'<p class="wf-finding-next"><strong>Next step:</strong> {esc(f.get("remediation"))}</p>' if f.get("remediation") else "")
                + f'<div class="wf-finding-meta"><div><strong>Sources:</strong> {esc(refs or "none recorded")}</div>'
                f'<div><strong>Missing:</strong> {esc(", ".join(f.get("missing") or []) or "none recorded")} · '
                f'<strong>Inputs:</strong> <span class="mono">{esc(json.dumps(f.get("inputs") or {}, default=str))}</span></div></div></details></div>')
    return out or "<p>No findings.</p>"


@router.get("/{jid}", response_class=HTMLResponse)
def journey_start(jid: str, req: Request):
    if jid not in JOURNEYS:
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": "Unknown journey"}, status_code=404)
    if "state" in req.query_params or "step" in req.query_params:
        return _invalid_journey(jid, "Old review links cannot restore answers. Start again.")
    perspective = req.query_params.get("perspective") or "employee"
    if perspective not in dict(QUESTIONS["perspective"]["options"]):
        return _invalid_journey(jid, "Invalid perspective.")
    return _render_step(jid, {"perspective": perspective, "answers": {"perspective": perspective}}, 0)


@router.post("/{jid}", response_class=HTMLResponse)
async def journey_step(jid: str, req: Request):
    if jid not in JOURNEYS:
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": "Unknown journey"}, status_code=404)
    from app.ui import workspace as ws
    notice = jid in ("ccma_prep", "dismissed")
    if _grievance_help(jid) and not grievance_origin_ok(req, allow_opaque_same_origin=True):
        return _invalid_journey(jid, "Invalid origin.")
    try:
        form = await ws._form(req, unique=True)
        state = _decode(jid, form.get("state", ""))
        if _grievance_help(jid):
            _check_grievance_state(jid, state)
            check_grievance_input({k: v for k, v in form.items() if k != "state"})
            for key in (k for step_fields in JOURNEYS[jid]["steps"] for k in step_fields):
                flags = [form[key + suffix] for suffix in ("__unknown", "__na") if key + suffix in form]
                if flags and (flags != ["yes"] or form.get(key, "").strip()):
                    return _invalid_journey(jid, "Contradictory answers.")
    except ValueError as exc:
        return _invalid_journey(jid, str(exc))
    answers = dict(state["answers"])
    try:
        step = int(form.get("step") or 0)
    except ValueError:
        return _invalid_journey(jid, "Invalid journey step.")
    action = form.get("action") or "next"
    steps = _steps_for(jid, answers)
    if step < 0 or step > len(steps):
        return _invalid_journey(jid, "Invalid journey step.")
    if action.startswith("change:"):
        if (step != len(steps) or form.keys() != {"state", "step", "action"}
                or action not in {f"change:{i}" for i in range(len(steps))}):
            return _invalid_journey(jid, "Invalid correction step.")
        return _render_step(jid, state, int(action.split(":")[1]))
    if action not in ("next", "back", "assess") or (action == "next" and step == len(steps)):
        return _invalid_journey(jid, "Invalid journey action.")
    if notice:
        questions = steps[step] if 0 <= step < len(steps) and action != "assess" else []
        allowed = {q["id"] + suffix for q in questions for suffix in ("", "__unknown", "__na")}
        if form.keys() - allowed - {"state", "step", "action"}:
            return _invalid_journey(jid, "Unexpected answer for this notice step.")
        for q in questions:
            flags = [form[k] for k in (q["id"] + "__unknown", q["id"] + "__na") if k in form]
            if not flags:
                continue
            if jid == "ccma_prep":
                # Milestone 1 CR02 contract: a single uncertainty checkbox overrides
                # any field value on ccma_prep (and strictly suppresses deadlines).
                if flags != ["yes"]:
                    return _invalid_journey(jid, "Choose one uncertainty option for each answer.")
            elif flags != ["yes"] or form.get(q["id"], "").strip():
                # BDR-04 contract: dismissed rejects contradictory value + checkbox.
                return _invalid_journey(jid, "Contradictory uncertainty answer. Choose one option for each answer.")
    if action == "back":
        return _render_step(jid, state, max(0, step - 1))
    if action == "assess":
        try:
            _saved_answers(jid, form.get("state") or "")
        except ValueError as exc:
            return _invalid_journey(jid, str(exc))
        return _render_result(jid, state)
    # collect this step's answers (if on a question step)
    if step < len(steps):
        for q in steps[step]:
            qid = q["id"]
            if form.get(f"{qid}__unknown") == "yes":
                answers[qid] = "unknown"
            elif form.get(f"{qid}__na") == "yes":
                answers[qid] = "na"
            else:
                val = (form.get(qid) or "").strip()
                if q["type"] == "number" and val:
                    try:
                        float(val)
                    except ValueError:
                        state["answers"] = answers
                        return _render_step(jid, state, step, error=f"“{q['label']}” needs a number. Your other answers are kept.")
                if q["type"] == "date" and val:
                    try:
                        date.fromisoformat(val)
                    except ValueError:
                        state["answers"] = answers
                        return _render_step(jid, state, step, error=f"“{q['label']}” needs a date like 2026-03-01. Your other answers are kept.")
                if jid == "dismissed" and qid == "dismissal_ground" and not val:
                    val = "unknown"
                answers[qid] = val
        state["answers"] = answers
        if _grievance_help(jid):
            try:
                _check_grievance_state(jid, state)
            except ValueError as exc:
                return _invalid_journey(jid, str(exc))
        steps = _steps_for(jid, answers)
        # Conditional questions that became visible due to this step's answers
        # must be asked before advancing (no skipped dependent questions).
        for i, visible in enumerate(steps):
            if i <= step and any(q["id"] not in answers for q in visible):
                return _render_step(jid, state, i)
    return _render_step(jid, state, step + 1)


def _render_result(jid, state):
    answers = state.get("answers", {})
    journey = JOURNEYS[jid]
    try:
        findings = _run_engine(jid, answers)
    except ValueError as exc:
        return _invalid_journey(jid, str(exc))
    missing_all = sorted({m for f in findings for m in (f.get("missing") or [])})
    ev = EVIDENCE.get(journey["kind"], [])
    ev_list = "".join(f"<li>{esc(x)}</li>" for x in ev)
    safety = _journey_banner(jid)
    if _grievance_help(jid) and answers.get("immediate_safety") == "yes":
        safety = '<div class="err" role="alert">Immediate safety concern. Act now.</div>' + safety
    manual = ""
    if journey.get("manual_only"):
        manual = ('<div class="notice"><span class="badge st-copper wf-notice-badge">Human review required</span> '
                  'This journey has no verified assessment engine for a legal conclusion, so it gives you a '
                  'preparation workflow only and refers the decision to qualified review / the professional workspace.</div>')
    steps = _steps_for(jid, answers)
    total = len(steps) + 2
    journey2 = journey
    missing_cls = "card wf-missing-box" if missing_all else "card wf-missing-box is-clear"
    missing_badge = '<span class="badge st-warn">Missing / Unknown</span> ' if missing_all else '<span class="badge st-mut">None recorded</span> '
    body = f"""<section class="wf-head">
<p class="eyebrow">Guided journey · Results</p>
<h1>{esc(journey2['title'])} — results</h1>
<p class="wf-meta"><span class="num">Step {total} of {total}</span> · Unsaved assessment summary</p>
<div class="bar-track wf-progress" role="progressbar" aria-valuenow="{total}" aria-valuemax="{total}"><div class="bar" style="width:100%"></div></div>
</section>{safety}{manual}
<p>These findings are based only on the answers you gave. “Unknown” means information is missing — it is not evidence for or against anyone.</p>
{_findings_plain(findings)}
<h2>Still missing</h2><div class="{missing_cls}"><p>{missing_badge}{esc(", ".join(missing_all) or "Nothing recorded as missing by the checks.")}</p></div>
<h2>Evidence checklist</h2><div class="card wf-checklist-card"><ul>{ev_list}</ul></div>
<h2>Save or export</h2>
<div class="card wf-save-card">
<form method="post" action="/guided/journey/{jid}/save"><input type="hidden" name="state" value="{esc(_encode(jid, state))}">
<label for="save_mode">Save as a case</label><select id="save_mode" name="save_mode"><option value="demo">Demo vault (synthetic, no password needed)</option><option value="real">Personal vault (synthetic only, unlock in Settings first)</option></select>
<div class="wf-actions"><button class="btn" type="submit">Save as a case</button>
<a class="btn ghost" href="/app/documents?template={esc(journey2['template'])}">Create a draft document</a>
<a class="btn ghost" href="/guided/journey/{jid}">Start again</a></div></form></div>"""
    return HTMLResponse(_layout(journey2["title"], body))


def _invalid_journey(jid, message):
    if _grievance_help(jid):
        message = "Check the form and choices. Remove ID numbers and clinical details. Use synthetic references only."
        return HTMLResponse(_layout("Check answers", GRIEVANCE_HELP +
            f'<div class="err" role="alert">Nothing was saved. {message} '
            f'<a href="/guided/journey/{jid}">Start again</a></div>'), status_code=400)
    return HTMLResponse(_layout("Check answers", f'<div class="err" role="alert">{esc(message)} '
                        'Nothing was saved. Go back and correct the answers.</div>'), status_code=400)


def _saved_answers(jid, encoded):
    state = _decode(jid, encoded)
    if _grievance_help(jid):
        _check_grievance_state(jid, state)
    answers = state.get("answers") if isinstance(state, dict) else None
    allowed = {key for step in JOURNEYS[jid]["steps"] for key in step}
    if not isinstance(answers, dict) or not allowed.intersection(answers):
        raise ValueError("Missing or invalid journey answers.")
    for key, value in answers.items():
        if key not in allowed | {"perspective"} or not isinstance(value, str):
            raise ValueError("Unexpected journey field or value.")
        question = QUESTIONS[key]
        if value in case_facts.UNRECORDED:
            continue
        if question["type"] == "select" and value not in dict(question["options"]):
            raise ValueError(f"Invalid choice for {key}.")
        if question["type"] == "date":
            date.fromisoformat(value)
        if question["type"] == "number" and pay_rules._dec(value) is None:
            raise ValueError(f"Invalid number for {key}.")
    return answers


@router.post("/{jid}/save", response_class=HTMLResponse)
async def journey_save(jid: str, req: Request):
    if jid not in JOURNEYS:
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": "Unknown journey"}, status_code=404)
    from app.ui import workspace as ws
    try:
        notice = jid in ("ccma_prep", "dismissed")
        form = await ws._form(req, unique=True)
        if _grievance_help(jid) and (
                not grievance_origin_ok(req, allow_opaque_same_origin=True)
                or form.keys() != {"state", "save_mode"}):
            return _invalid_journey(jid, "Invalid submission.")
        if notice and form.keys() - {"state", "save_mode"}:
            raise ValueError("Unexpected fields in notice submission.")
        if _grievance_help(jid) and form.get("save_mode") == "real" and not ws._ok(ws._ensure("real")):
            return HTMLResponse(_layout("Save as a case", GRIEVANCE_HELP +
                '<div role="alert">Your vault is locked. Nothing was saved. Unlock in Settings first.</div>'))
        answers = _saved_answers(jid, form.get("state") or "")
    except ValueError as exc:
        return _invalid_journey(jid, str(exc))
    mode = form.get("save_mode", "demo")
    if mode not in ("demo", "real"):
        return _invalid_journey(jid, "Choose a valid vault.")
    v = ws._ensure(mode)
    if not ws._ok(v):
        return HTMLResponse(_layout("Save as a case",
            '<div class="err" role="alert">Your vault is locked. Unlock it in <a href="/app/settings">Settings &amp; privacy</a>, then re-run this guided journey to save. '
            'Nothing was saved.</div><p><a class="btn" href="/guided">Guided home</a></p>'))
    kind = JOURNEYS[jid]["kind"]
    facts = case_facts.canonical(answers)
    if jid == "dismissed" and not (facts.get("dismissal_ground") or "").strip():
        facts["dismissal_ground"] = "unknown"
    facts.setdefault("title_ref", answers.get("case_title", ""))
    title = "Guided: " + (answers.get("case_title") or JOURNEYS[jid]["title"])
    try:
        findings = ws.case_findings({"kind": kind, "facts": facts, "title": title})
    except ValueError as exc:
        return _invalid_journey(jid, str(exc))
    cid, case_nonce = ws.create_case_snapshot(mode, title, kind, facts)
    try:
        ws.save_findings(mode, cid, findings, case_nonce)
    except ws.AssessmentConflict as exc:
        return ws.assessment_error(mode, str(exc))
    except Exception:
        link = f"/app/cases/{cid}{ws._demo_q(mode)}"
        return HTMLResponse(_layout("Assessment unavailable",
            f'<div class="err" role="alert">Case saved, but the assessment could not be stored. '
            f'<a href="{link}">Open the case and retry the assessment</a>.</div>'), status_code=500)
    q = "?demo=1" if mode == "demo" else ""
    return RedirectResponse(f"/app/cases/{cid}{q}", status_code=303)
