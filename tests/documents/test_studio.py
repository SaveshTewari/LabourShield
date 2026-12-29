"""Document studio tests (Agent 13) — spec §4 Document studio row."""
import io
import re

import pytest
from docx import Document

from app.modules.documents.studio import (
    DRAFT_LABEL,
    TEMPLATES,
    render_draft,
    validate_draft,
)

FULL_FIELDS = {
    "counselling_memo": {
        "employee_name": "Synthetic Employee",
        "meeting_date": "2026-12-01",
        "manager_name": "Synthetic Manager",
        "counselling_topic": "Repeated lateness (synthetic example)",
        "summary_of_discussion": "Discussed the synthetic example.",
        "agreed_next_steps": "Review rota together next week.",
    },
    "grievance_acknowledgement": {
        "grievant_name": "Synthetic Employee",
        "acknowledgement_date": "2026-12-02",
        "case_reference": "GRV-SYNTHETIC-1",
        "grievance_summary": "Synthetic summary as supplied.",
        "contact_for_updates": "counselling-office@example.invalid",
    },
    "ccma_bundle_index_cover": {
        "case_reference": "CCMA-SYNTHETIC-1",
        "matter_title": "Synthetic matter",
        "prepared_by": "Synthetic Manager",
        "preparation_date": "2026-12-03",
        "exhibit_index": "1. Synthetic exhibit A",
    },
    "contract_amendment_proposal": {
        "employee_name": "Synthetic Employee",
        "organisation_name": "Synthetic Organisation",
        "current_clause_reference": "Clause 4 (as supplied)",
        "proposed_effective_date": "2027-01-01",
        "proposed_change_summary": "Synthetic proposed wording.",
        "proposed_effect": "Effect in the user's words.",
    },
}


def docx_text(docx_bytes):
    doc = Document(io.BytesIO(docx_bytes))
    return "\n".join(p.text for p in doc.paragraphs)


def test_templates_have_required_structure_and_link_labels_only():
    # Phase 4 added context-aware administrative templates (spec §6).
    assert set(TEMPLATES) == {
        "counselling_memo",
        "grievance_acknowledgement",
        "ccma_bundle_index_cover",
        "contract_amendment_proposal",
        "incident_record",
        "employee_response_record",
        "request_for_information",
        "grievance_escalation_note",
        "meeting_preparation_checklist",
        "contract_review_summary",
        "pay_assessment_summary",
        "dispute_preparation_summary",
        "evidence_index",
    }
    expected_workflows = {
        "counselling_memo": "discipline",
        "grievance_acknowledgement": "grievance",
        "ccma_bundle_index_cover": "ccma",
        "contract_amendment_proposal": "contract",
        "incident_record": "incident",
        "employee_response_record": "incident",
        "request_for_information": "workflow",
        "grievance_escalation_note": "grievance",
        "meeting_preparation_checklist": "workflow",
        "contract_review_summary": "contracts",
        "pay_assessment_summary": "pay",
        "dispute_preparation_summary": "ccma",
        "evidence_index": "bundles",
    }
    for template_id, tpl in TEMPLATES.items():
        assert tpl["title"]
        assert tpl["body_template"]
        assert tpl["required_fields"]
        assert tpl["source_note"]
        assert tpl["workflow"] == expected_workflows[template_id]
        assert tpl["rule_ids"]
        assert "draft" in tpl["source_note"].lower()
        placeholders = set(re.findall(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}", tpl["body_template"]))
        assert placeholders == set(tpl["required_fields"]), template_id


@pytest.mark.parametrize("template_id", sorted(FULL_FIELDS))
def test_render_full_fields_has_label_synthetic_appendix_and_blank_signature(template_id):
    rendered = render_draft(template_id, dict(FULL_FIELDS[template_id]))
    assert rendered["draft_label"] == "DRAFT — NOT SIGNED — REVIEW REQUIRED"
    assert rendered["missing"] == []
    html = rendered["html"]
    assert DRAFT_LABEL in html
    assert "Synthetic/demo" in html
    assert "Source appendix" in html
    for rule_id in TEMPLATES[template_id]["rule_ids"]:
        assert rule_id in html
    assert "Signature: ______________________________" in html
    assert "Sign only after review" in html
    assert "[MISSING" not in html
    assert "{{" not in html
    assert validate_draft(rendered, FULL_FIELDS[template_id]) == []


def test_missing_field_is_visible_not_invented():
    fields = dict(FULL_FIELDS["counselling_memo"])
    del fields["employee_name"]
    rendered = render_draft("counselling_memo", fields)
    assert rendered["missing"] == ["employee_name"]
    assert "[MISSING: employee_name]" in rendered["html"]
    # No placeholder left behind and nothing invented in its place.
    assert "{{" not in rendered["html"]
    assert "Employee: [MISSING: employee_name]" in rendered["html"]


def test_blank_and_whitespace_values_count_as_missing():
    fields = dict(FULL_FIELDS["grievance_acknowledgement"])
    fields["grievance_summary"] = "   "
    fields["case_reference"] = None
    rendered = render_draft("grievance_acknowledgement", fields)
    assert set(rendered["missing"]) == {"grievance_summary", "case_reference"}
    assert "[MISSING: grievance_summary]" in rendered["html"]
    assert "[MISSING: case_reference]" in rendered["html"]


def test_xss_payload_in_name_field_is_escaped_in_html():
    fields = dict(FULL_FIELDS["counselling_memo"])
    fields["employee_name"] = '<script>alert("xss")</script>'
    rendered = render_draft("counselling_memo", fields)
    assert "<script>" not in rendered["html"]
    assert "&lt;script&gt;" in rendered["html"]
    assert "&quot;xss&quot;" in rendered["html"]


def test_docx_bytes_open_and_contain_draft_and_missing_marker():
    fields = dict(FULL_FIELDS["ccma_bundle_index_cover"])
    del fields["exhibit_index"]
    rendered = render_draft("ccma_bundle_index_cover", fields)
    text = docx_text(rendered["docx_bytes"])
    assert DRAFT_LABEL in text
    assert "DRAFT" in text
    assert "[MISSING: exhibit_index]" in text
    assert "Synthetic/demo" in text
    assert "Source appendix" in text
    assert "Sign only after review" in text


def test_unknown_template_raises():
    with pytest.raises((ValueError, KeyError)):
        render_draft("no_such_template", {})


def test_validate_catches_leftover_placeholders_and_missing_markers():
    rendered = render_draft("counselling_memo", dict(FULL_FIELDS["counselling_memo"]))
    tampered = dict(rendered)
    tampered["html"] = rendered["html"] + "\n{{ employee_name }} [MISSING: meeting_date]"
    warnings = validate_draft(tampered, FULL_FIELDS["counselling_memo"])
    assert any("placeholder" in w and "{{" in w for w in warnings)
    assert any("[MISSING: meeting_date]" in w for w in warnings)


def test_validate_fails_when_draft_label_absent():
    warnings = validate_draft("<html><body>plain text, no label</body></html>", {})
    assert warnings
    assert any("FAIL" in w and "draft label absent" in w for w in warnings)


def test_validate_flags_missing_fields_from_complete_render():
    fields = dict(FULL_FIELDS["contract_amendment_proposal"])
    del fields["proposed_effect"]
    rendered = render_draft("contract_amendment_proposal", fields)
    warnings = validate_draft(rendered, fields)
    assert any("[MISSING: proposed_effect]" in w for w in warnings)
