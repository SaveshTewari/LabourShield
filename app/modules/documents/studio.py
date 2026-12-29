"""Document studio (Agent 13) — draft templates, HTML + DOCX rendering.

Spec §4 (Document studio): templates linked to verified rules/workflow;
preview editable drafts; placeholders and missing facts visible; export
HTML or DOCX as implemented. No invented dates/names, draft label,
source appendix, no automatic signatures.

Scope limits (honest):
- Templates carry workflow/rule *labels only*. No legal conclusion is
  asserted; every output is headed DRAFT_LABEL and says review required.
- PDF export is lead/integration scope and is NOT implemented here.
- Pure rendering: no I/O except building in-memory DOCX bytes.
"""
from __future__ import annotations

import html as _html
import io
import re

__all__ = [
    "TEMPLATES",
    "DRAFT_LABEL",
    "SYNTHETIC_NOTE",
    "UnknownTemplateError",
    "render_draft",
    "validate_draft",
]

DRAFT_LABEL = "DRAFT — NOT SIGNED — REVIEW REQUIRED"
SYNTHETIC_NOTE = (
    "Synthetic/demo draft only — prototype. Use synthetic data; "
    "draft — review required before any use."
)
SIGNATURE_LINE = "Signature: ______________________________"
SIGNATURE_NOTE = "Sign only after review. Signature line is intentionally blank."

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")
_MISSING_RE = re.compile(r"\[MISSING:\s*([^\]]+)\]")
_LEFTOVER_RE = re.compile(r"\{\{\s*([A-Za-z0-9_]*)\s*\}\}")


class UnknownTemplateError(ValueError, KeyError):
    """Raised for an unknown template_id (both a ValueError and a KeyError)."""


def _template(title, body_template, required_fields, workflow, rule_ids, source_note):
    return {
        "title": title,
        "body_template": body_template,
        "required_fields": list(required_fields),
        "workflow": workflow,
        "rule_ids": list(rule_ids),
        "source_note": source_note,
    }


TEMPLATES: dict[str, dict] = {
    "counselling_memo": _template(
        title="Counselling Memo",
        body_template=(
            "Counselling memo — draft for review.\n\n"
            "Employee: {{employee_name}}\n"
            "Meeting date (as supplied by user): {{meeting_date}}\n"
            "Meeting led by: {{manager_name}}\n\n"
            "Topic recorded for discussion: {{counselling_topic}}\n\n"
            "Summary of discussion (as supplied by user): {{summary_of_discussion}}\n\n"
            "Agreed next steps recorded by user: {{agreed_next_steps}}\n\n"
            "This draft records what the user supplied for review. It makes "
            "no finding and proposes no sanction."
        ),
        required_fields=[
            "employee_name",
            "meeting_date",
            "manager_name",
            "counselling_topic",
            "summary_of_discussion",
            "agreed_next_steps",
        ],
        workflow="discipline",
        rule_ids=["discipline:counselling_memo_draft"],
        source_note=(
            "Workflow label: discipline (progressive discipline, Spec \u00a74). "
            "Linked rule label: discipline:counselling_memo_draft. "
            "Labels only \u2014 draft \u2014 review required; no legal claim made."
        ),
    ),
    "grievance_acknowledgement": _template(
        title="Grievance Acknowledgement",
        body_template=(
            "Acknowledgement of a grievance submission — draft for review.\n\n"
            "Submitted by: {{grievant_name}}\n"
            "Date of acknowledgement (as supplied by user): {{acknowledgement_date}}\n"
            "Reference (as supplied by user): {{case_reference}}\n\n"
            "Summary as supplied by user: {{grievance_summary}}\n\n"
            "Contact for updates (as supplied by user): {{contact_for_updates}}\n\n"
            "This draft acknowledges receipt only. It makes no finding "
            "about the grievance."
        ),
        required_fields=[
            "grievant_name",
            "acknowledgement_date",
            "case_reference",
            "grievance_summary",
            "contact_for_updates",
        ],
        workflow="grievance",
        rule_ids=["grievance:acknowledgement_draft"],
        source_note=(
            "Workflow label: grievance (Spec \u00a74). "
            "Linked rule label: grievance:acknowledgement_draft. "
            "Labels only \u2014 draft \u2014 review required; no legal claim made."
        ),
    ),
    "ccma_bundle_index_cover": _template(
        title="CCMA Bundle Index Cover",
        body_template=(
            "Bundle index cover — draft for review. No filing is made by this document.\n\n"
            "Case reference (as supplied by user): {{case_reference}}\n"
            "Matter title (as supplied by user): {{matter_title}}\n"
            "Prepared by (as supplied by user): {{prepared_by}}\n"
            "Preparation date (as supplied by user): {{preparation_date}}\n\n"
            "Index of exhibits (one per line, as supplied by user):\n"
            "{{exhibit_index}}\n\n"
            "This cover lists only what the user supplied for review. It "
            "claims no acceptance by any forum."
        ),
        required_fields=[
            "case_reference",
            "matter_title",
            "prepared_by",
            "preparation_date",
            "exhibit_index",
        ],
        workflow="ccma",
        rule_ids=["ccma:bundle_index_cover_draft"],
        source_note=(
            "Workflow label: ccma (CCMA workspace / bundle builder, Spec \u00a74). "
            "Linked rule label: ccma:bundle_index_cover_draft. "
            "Labels only \u2014 draft \u2014 review required; no legal claim made."
        ),
    ),
    "contract_amendment_proposal": _template(
        title="Contract Amendment Proposal",
        body_template=(
            "Proposed amendment — draft for review. This draft does not amend "
            "any existing contract by itself.\n\n"
            "Employee: {{employee_name}}\n"
            "Organisation (as supplied by user): {{organisation_name}}\n"
            "Current clause reference (as supplied by user): {{current_clause_reference}}\n"
            "Proposed effective date (as supplied by user): {{proposed_effective_date}}\n\n"
            "Proposed change (as supplied by user): {{proposed_change_summary}}\n\n"
            "Effect sought, in the user's words: {{proposed_effect}}\n\n"
            "Review and agreement by the parties is required before any change takes effect."
        ),
        required_fields=[
            "employee_name",
            "organisation_name",
            "current_clause_reference",
            "proposed_effective_date",
            "proposed_change_summary",
            "proposed_effect",
        ],
        workflow="contract",
        rule_ids=["contracts:amendment_proposal_draft"],
        source_note=(
            "Workflow label: contracts (contract/policy auditor, Spec \u00a74). "
            "Linked rule label: contracts:amendment_proposal_draft. "
            "Labels only \u2014 draft \u2014 review required; no legal claim made."
        ),
    ),
    # Phase 4 context-aware administrative templates (NOT official forms).
    "incident_record": _template("Incident Record (administrative draft)",
        "Incident record — draft for review.\nDate as supplied: {{incident_date}}\nReported by: {{reported_by}}\nSummary as supplied: {{summary}}\nPersons present (as supplied): {{persons_present}}\nThis records a report only; it makes no finding.",
        ["incident_date", "reported_by", "summary", "persons_present"], "incident", ["incident:record_draft"],
        "Administrative draft template. Not an official form. Review required."),
    "employee_response_record": _template("Employee Response Record (draft)",
        "Employee response record — draft.\nEmployee reference: {{employee_ref}}\nResponse as supplied by the employee: {{response_text}}\nRecorded on (as supplied): {{recorded_date}}\nRecording does not imply agreement or disagreement by either party.",
        ["employee_ref", "response_text", "recorded_date"], "incident", ["incident:response_record_draft"],
        "Administrative draft template. Not an official form. Review required."),
    "request_for_information": _template("Request for Information (draft)",
        "Request for information — draft.\nRequested from: {{requested_from}}\nInformation requested: {{information_requested}}\nReason (as supplied): {{reason}}\nDate requested (as supplied): {{request_date}}\nPlease confirm once supplied so the record can be updated.",
        ["requested_from", "information_requested", "reason", "request_date"], "workflow", ["workflow:request_info_draft"],
        "Administrative draft template. Not an official form. Review required."),
    "grievance_escalation_note": _template("Grievance Escalation Note (confidential draft)",
        "CONFIDENTIAL — Grievance escalation note (draft).\nCategory: {{category}}\nComplainant reference: {{complainant_ref}}\nReason for escalation (as supplied): {{escalation_reason}}\nEscalated to (role/reference): {{escalated_to}}\nHandle confidentially; do not circulate beyond those who need to know.",
        ["category", "complainant_ref", "escalation_reason", "escalated_to"], "grievance", ["grievance:escalation_note_draft"],
        "Administrative draft template. Not an official form. Review required."),
    "meeting_preparation_checklist": _template("Meeting Preparation Checklist (draft)",
        "Meeting preparation checklist — draft.\nPurpose (as supplied): {{purpose}}\nDate (as supplied): {{meeting_date}}\nAttendees (references): {{attendees}}\nDocuments to bring (as supplied): {{documents_to_bring}}\nQuestions to cover: {{questions}}",
        ["purpose", "meeting_date", "attendees", "documents_to_bring", "questions"], "workflow", ["workflow:meeting_prep_draft"],
        "Administrative draft template. Not an official form. Review required."),
    "contract_review_summary": _template("Contract Review Summary (draft)",
        "Contract review summary — draft for review.\nDocument reviewed (as supplied): {{document_name}}\nClauses located: {{clauses_located}}\nItems needing attention (as supplied): {{items_needing_attention}}\nReviewer notes: {{reviewer_notes}}\nThis summary does not certify compliance.",
        ["document_name", "clauses_located", "items_needing_attention", "reviewer_notes"], "contracts", ["contracts:review_summary_draft"],
        "Administrative draft template. Not an official form. Review required."),
    "pay_assessment_summary": _template("Pay Assessment Summary (draft)",
        "Pay assessment summary — draft.\nPay amount as supplied: {{pay_amount}}\nBasis: {{pay_basis}}\nAssessment date: {{assessment_date}}\nFindings recorded by user (copy): {{findings_summary}}\nCalculation trace is in the assessment result; this draft does not add conclusions.",
        ["pay_amount", "pay_basis", "assessment_date", "findings_summary"], "pay", ["pay:summary_draft"],
        "Administrative draft template. Not an official form. Review required."),
    "dispute_preparation_summary": _template("Dispute Preparation Summary (draft)",
        "Dispute preparation summary — draft (not an official CCMA form).\nDispute type (as supplied): {{dispute_type}}\nKey dates (as supplied): {{key_dates}}\nDocuments held (as supplied): {{documents_held}}\nOutstanding information: {{outstanding_information}}\nOfficial CCMA forms must be obtained from the CCMA; none is reproduced here.",
        ["dispute_type", "key_dates", "documents_held", "outstanding_information"], "ccma", ["ccma:prep_summary_draft"],
        "Administrative draft template. Not an official form. Review required."),
    "evidence_index": _template("Evidence Index (draft)",
        "Evidence index — draft.\nCase reference: {{case_ref}}\nExhibits (as supplied): {{exhibits}}\nIndex prepared on (as supplied): {{prepared_date}}\nHashes and page ranges are generated by the bundle builder, not typed here.",
        ["case_ref", "exhibits", "prepared_date"], "bundles", ["bundles:index_draft"],
        "Administrative draft template. Not an official form. Review required."),
}


def _is_missing(value) -> bool:
    if value is None:
        return True
    if isinstance(value, str) and value.strip() == "":
        return True
    return False


def _get_template(template_id: str) -> dict:
    tpl = TEMPLATES.get(template_id)
    if tpl is None:
        raise UnknownTemplateError(
            f"unknown template_id: {template_id!r} "
            f"(known: {', '.join(sorted(TEMPLATES))})"
        )
    return tpl


def _substitute(body: str, fields: dict) -> str:
    """Single-pass substitution; missing -> visible [MISSING: field]."""

    def repl(match: re.Match) -> str:
        name = match.group(1)
        value = fields.get(name)
        if _is_missing(value):
            return f"[MISSING: {name}]"
        return str(value)

    return _PLACEHOLDER_RE.sub(repl, body)


def _appendix_lines(tpl: dict) -> list[str]:
    lines = [
        f"Workflow: {tpl['workflow']}",
        f"Source note: {tpl['source_note']}",
    ]
    lines.extend(f"Linked rule label: {rule_id}" for rule_id in tpl["rule_ids"])
    lines.append(
        "Rule/workflow links above are labels only \u2014 draft \u2014 review required."
    )
    return lines


def _render_html(tpl: dict, body_text: str) -> str:
    # body_text is plain substituted text; escape everything, then
    # turn newlines into <br> and blank-line breaks into paragraphs.
    paragraphs = []
    for block in re.split(r"\n\s*\n", body_text.strip()):
        escaped = _html.escape(block, quote=True)
        paragraphs.append("<p>" + escaped.replace("\n", "<br>\n") + "</p>")
    body_html = "\n".join(paragraphs)

    appendix_items = "\n".join(
        f"<li>{_html.escape(line, quote=True)}</li>" for line in _appendix_lines(tpl)
    )
    title = _html.escape(tpl["title"], quote=True)
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        f"<title>{title} \u2014 {DRAFT_LABEL}</title>\n</head>\n<body>\n"
        "<header>\n"
        f'<p class="draft-label">{_html.escape(DRAFT_LABEL, quote=True)}</p>\n'
        f'<p class="synthetic-note">{_html.escape(SYNTHETIC_NOTE, quote=True)}</p>\n'
        "</header>\n<main>\n"
        f"<h1>{title}</h1>\n"
        f"{body_html}\n"
        '<section class="signature">\n'
        f"<p>{_html.escape(SIGNATURE_LINE, quote=True)}</p>\n"
        f"<p><em>{_html.escape(SIGNATURE_NOTE, quote=True)}</em></p>\n"
        "</section>\n</main>\n"
        '<footer class="source-appendix">\n'
        "<h2>Source appendix</h2>\n<ul>\n"
        f"{appendix_items}\n</ul>\n"
        "<p>Labels only \u2014 draft \u2014 review required. "
        "No legal conclusion is asserted by this draft.</p>\n"
        "</footer>\n</body>\n</html>\n"
    )


def _render_docx(tpl: dict, body_text: str) -> bytes:
    from docx import Document

    doc = Document()
    doc.add_heading(tpl["title"], level=1)
    doc.add_paragraph(DRAFT_LABEL)
    doc.add_paragraph(SYNTHETIC_NOTE)
    for paragraph in body_text.strip().split("\n\n"):
        lines = paragraph.split("\n")
        text = "\n".join(lines)
        doc.add_paragraph(text)
    doc.add_paragraph(SIGNATURE_LINE)
    doc.add_paragraph(SIGNATURE_NOTE)
    doc.add_heading("Source appendix", level=2)
    for line in _appendix_lines(tpl):
        doc.add_paragraph(line, style="List Bullet")
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def render_draft(template_id: str, fields: dict) -> dict:
    """Render a draft from a template.

    Returns {html, docx_bytes, missing, draft_label}.
    ``missing`` lists required fields that are absent/None/blank; those
    render visibly as ``[MISSING: field_name]`` \u2014 never invented values.
    All user values are HTML-escaped in the HTML output. The signature
    line is always blank. Unknown template_id raises UnknownTemplateError.
    """
    tpl = _get_template(template_id)
    if fields is None:
        fields = {}
    if not isinstance(fields, dict):
        raise TypeError(f"fields must be a dict, got {type(fields).__name__}")

    missing = [
        name for name in tpl["required_fields"] if _is_missing(fields.get(name))
    ]
    # Any placeholder used in the body but absent is also visibly missing,
    # even if not listed as required (templates keep these sets equal).
    body_placeholders = _PLACEHOLDER_RE.findall(tpl["body_template"])
    missing = list(missing) + [
        name
        for name in dict.fromkeys(body_placeholders)
        if name not in missing and _is_missing(fields.get(name))
    ]

    body_text = _substitute(tpl["body_template"], fields)
    return {
        "html": _render_html(tpl, body_text),
        "docx_bytes": _render_docx(tpl, body_text),
        "missing": missing,
        "draft_label": DRAFT_LABEL,
    }


def _rendered_text(rendered) -> str:
    if rendered is None:
        return ""
    if isinstance(rendered, str):
        return rendered
    if isinstance(rendered, bytes):
        return rendered.decode("utf-8", errors="ignore")
    if isinstance(rendered, dict):
        for key in ("html", "text", "body", "content"):
            value = rendered.get(key)
            if isinstance(value, str) and value:
                return value
        return ""
    return str(rendered)


def validate_draft(rendered, fields=None) -> list[str]:
    """Validate a rendered draft; return a list of warning strings ([] = clean).

    Fails (warning) when: a ``[MISSING`` marker is present, any ``{{``
    placeholder remains, or the draft label is absent (FAIL).
    """
    warnings: list[str] = []
    text = _rendered_text(rendered)

    label_ok = DRAFT_LABEL in text
    if isinstance(rendered, dict) and rendered.get("draft_label") is not None:
        if rendered.get("draft_label") != DRAFT_LABEL:
            label_ok = False
    if not label_ok:
        warnings.append(
            f"FAIL: draft label absent \u2014 expected {DRAFT_LABEL!r} in output"
        )

    for name in dict.fromkeys(m.group(1).strip() for m in _MISSING_RE.finditer(text)):
        warnings.append(f"[MISSING: {name}] present \u2014 required field not supplied")

    # Also honour an explicit missing list on a rendered dict.
    if isinstance(rendered, dict):
        for name in rendered.get("missing") or []:
            msg = f"[MISSING: {name}] present \u2014 required field not supplied (missing list)"
            if msg not in warnings:
                warnings.append(msg)

    for name in dict.fromkeys(m.group(1).strip() for m in _LEFTOVER_RE.finditer(text)):
        token = "{{" + (f" {name} " if name else "") + "}}"
        warnings.append(f"leftover placeholder {token!r} present in rendered draft")

    return warnings
