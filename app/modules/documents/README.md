# Document studio (Agent 13)

Owned scope: `app/modules/documents/`, `tests/documents/`. Prototype only,
synthetic data only. See Spec §4 "Document studio" row and `docs/CONTRACTS.md`.

## Module

`app/modules/documents/studio.py`

- `TEMPLATES` — dict of template id -> `{title, body_template, required_fields,
  source_note}` plus labelling keys `workflow` and `rule_ids`:
  - `counselling_memo` — workflow `discipline`, rule label `discipline:counselling_memo_draft`
  - `grievance_acknowledgement` — workflow `grievance`, rule label `grievance:acknowledgement_draft`
  - `ccma_bundle_index_cover` — workflow `ccma`, rule label `ccma:bundle_index_cover_draft`
  - `contract_amendment_proposal` — workflow `contract`, rule label `contracts:amendment_proposal_draft`

  Workflow/rule links are **labels only** — no legal claim is made beyond
  "draft — review required". Rule labels are unverified placeholders for
  linking, not citations; the lead/source-librarian must bind them to
  verified rules in `data/sources/registry.json` before any legal reliance.

- `render_draft(template_id, fields: dict) -> {html, docx_bytes, missing, draft_label}`
  - `draft_label` is always `DRAFT — NOT SIGNED — REVIEW REQUIRED`.
  - Missing/blank/`None` required fields render visibly as
    `[MISSING: field_name]` and are listed in `missing`; values are never
    invented. Substitution is single-pass (user text containing `{{...}}`
    is not re-substituted).
  - All user values are HTML-escaped (`html.escape(..., quote=True)`) in
    the HTML output. DOCX contains the same plain text via python-docx.
  - Header shows the DRAFT label and a synthetic/demo note; a footer
    "Source appendix" lists the workflow, source note, and rule labels.
  - The signature line is always blank, with a "Sign only after review"
    note. Nothing supplied in `fields` can pre-fill a signature.
  - Unknown `template_id` raises `UnknownTemplateError` (a `ValueError`
    and `KeyError`).

- `validate_draft(rendered, fields=None) -> list[str]` (empty list = clean)
  - Warns on any `[MISSING: ...]` marker (or a non-empty `missing` list).
  - Warns on any leftover `{{placeholder}}`.
  - **FAILS** (warning prefixed `FAIL:`) when the draft label is absent
    from the rendered output or mismatches `draft_label`.

## Usage

```python
from app.modules.documents.studio import render_draft, validate_draft

rendered = render_draft("counselling_memo", {"employee_name": "Synthetic Employee"})
rendered["missing"]        # required fields not yet supplied
rendered["html"]           # str, escaped, headed DRAFT — NOT SIGNED — REVIEW REQUIRED
rendered["docx_bytes"]     # bytes, opens with python-docx
validate_draft(rendered)   # [] when clean; warnings otherwise
```

## Tests

```bash
.venv/bin/python -m pytest tests/documents -q
```

Covers: template structure/link labels; full renders (draft label,
synthetic note, source appendix, blank signature); missing fields visible
and not invented (incl. blank/`None`); XSS payload `<script>` in a name
field escaped in HTML; DOCX bytes re-open with python-docx and contain
`DRAFT` + `[MISSING: ...]`; unknown template raises; `validate_draft`
catches leftover placeholders, missing markers, and a missing draft label.

## Limitations

- **PDF export is lead/integration scope — not implemented here.** Only
  HTML and DOCX are produced, per task; the Spec §4 "clean PDF/HTML or
  DOCX as implemented" wording is satisfied by HTML/DOCX.
- No persistence, no DB, no UI wiring — rendering only. Integrating drafts
  into cases/storage is lead scope.
- Templates are neutral recording/acknowledgement shells. They assert no
  legal conclusion, sanction, deadline, or filing status, and must be
  reviewed by a human before use.
- `validate_draft` operates on rendered HTML/text (and the `missing` list);
  it does not re-open DOCX bytes, so a hand-tampered DOCX could diverge
  from validated HTML. Lead/integration should validate the artefact
  actually exported.
