"""Contract/policy auditor (Agent 6) — deterministic candidate screening.

Spec §4 (Contract/policy auditor) and §5 (source-first, fail-closed).

What this module does
---------------------
* ``classify_clauses(extract)`` splits extracted text into paragraphs and
  emits *candidate* clause classifications using deterministic
  keyword/pattern matching. Every candidate is marked
  ``confidence="candidate_unconfirmed"``: the user (external to this
  module) must confirm/correct any classification. Keyword hits are
  never presented as legal conclusions.
* ``audit_contract(extract, facts)`` screens the candidates against the
  written-particulars list verified from the primary BCEA text (see
  below) and returns ``app.core.findings.finding`` dicts.
* ``propose_amendment(clause, rule)`` returns an editable PROPOSED /
  UNREVIEWED draft string. It never modifies the original clause.

Verified source (and an important correction to the task wording)
------------------------------------------------------------------
The task brief referred to "BCEA s31 particulars". The primary text
fetched from gov.za does **not** support that citation:

* BCEA 75 of 1997, ``a75-97.pdf`` at
  https://www.gov.za/documents/basic-conditions-employment-act
  (file: https://www.gov.za/sites/default/files/gcis_document/201409/a75-97.pdf,
  retrieved 2026-12-15, SHA-256
  2c3ed41edb6833d4ab1faf31f8f182cb3081488ca4fdfb1480c121f8df29db9e,
  identical to ``data/sources/BCEA-75-1997.pdf``).
* In that Gazette (No. 18491, 5 December 1997) the written-particulars
  list is **s29(1)(a)-(p)** on printed p.28 (PDF p.15 of 40):
  "(a) the full name and address of the employer; (b) the name and
  occupation of the employee, or a brief description of the work ...
  (c) the place of work ... (d) the date on which the employment
  began; (e) the employee's ordinary hours of work and days of work;
  (f) the employee's wage or the rate and method of calculating wages;
  (g) the rate of pay for overtime work; (h) any other cash payments
  ...; (i) any payment in kind ... and the value ...; (j) how
  frequently remuneration will be paid; (k) any deductions ...;
  (l) the leave to which the employee is entitled; (m) the period of
  notice required to terminate employment, or ... the date when
  employment is to terminate; (n) a description of any council or
  sectoral determination ...; (o) any period of employment with a
  previous employer that counts towards the employee's period of
  employment; (p) a list of any other documents that form part of the
  contract ..., indicating a place that is reasonably accessible ...
  where a copy of each may be obtained."
* **s31 in the same text is "Keeping of records"** (printed p.30,
  PDF p.16), not particulars. No finding in this module cites s31 as
  the source of particulars.
* **s28(2)** (printed p.28) states ss29(1)(n), (o) and (p), 30, 31 and
  33 do not apply to (a) an employer who employs fewer than five
  employees and (b) the employment of a domestic worker. This module
  only applies that exception when ``facts`` explicitly state it.
* The BCEA Amendment Act 7 of 2018 and Labour Laws Amendment Act
  10 of 2018 PDFs fetched from gov.za (2026-12-15) were searched and
  neither amends the BCEA s29(1) list. Later/other amendments and
  current applicability as at any assessment date are **not**
  verified here: citations support only that the list above is the
  text of the 1997 Gazette retrieved. No output claims legal
  sufficiency or current-law compliance.

Categories with no verified s29 paragraph (disciplinary-rules
reference, probation, basic-pay definition as a standalone concept,
and leave sub-types beyond the generic s29(1)(l) "leave") are
classification candidates only, carry no s29 citation, and are
labelled unverified. Leave sub-types and basic-pay phrases feed the
relevant s29 candidate (l)/(f) respectively but their sub-content is
not assessed.

Fail-closed rules
-----------------
* Candidate found -> ``manual_review`` (never "compliant" /
  ``no_issue_in_scope``): a keyword hit does not prove the clause
  actually states the particular, completely or lawfully.
* Candidate missing, no scan suspected -> ``potential_concern``:
  "not found in extracted text — confirm manually, scanned pages
  excluded". This is a prompt to check, not a breach finding.
* Scan-suspected material present (top-level ``is_scan_suspected``,
  scan warnings, per-page flags, or ``facts["is_scan_suspected"]``)
  and candidate missing -> ``unknown``: absence cannot be concluded.
* No extracted text at all -> ``unknown`` for every particular.

Pay amounts are **not** assessed here. If ``facts`` contain rate
information, a single delegated finding points to pay-module results
(Agent 4); the national minimum wage is not reimplemented.
"""
from __future__ import annotations

import copy
import re

from app.core.findings import finding

__all__ = [
    "RULE_VERSION",
    "SOURCE_ID",
    "SOURCE_LOCATOR",
    "PARTICULARS",
    "EXTRA_CATEGORIES",
    "classify_clauses",
    "audit_contract",
    "propose_amendment",
]

RULE_VERSION = "contracts-audit-0.2.0-bdr04"

SOURCE_ID = "BCEA-75-1997"
SOURCE_LOCATOR = (
    "Government Gazette 18491, 5 December 1997, printed p.28 "
    "(PDF p.15 of 40 in a75-97.pdf from gov.za; SHA-256 "
    "2c3ed41edb6833d4ab1faf31f8f182cb3081488ca4fdfb1480c121f8df29db9e)"
)
_VERIFICATION_NOTE = (
    "verified_1997_gazette_text_only_current_applicability_unverified"
)
_NOT_FOUND_PHRASE = (
    "not found in extracted text \u2014 confirm manually, "
    "scanned pages excluded"
)

# ---------------------------------------------------------------------------
# Deterministic candidate patterns: (category, bcea_paragraph_candidate,
# [(pattern_label, regex), ...]). Matching is per paragraph, case-insensitive,
# on whitespace-collapsed text. A hit is a candidate only.
# ---------------------------------------------------------------------------

def _cat(category, paragraph, patterns):
    return (category, paragraph, tuple(patterns))


_CATEGORIES = (
    _cat("parties_employer_employee", "29(1)(a); 29(1)(b)", [
        ("employer_before_employee",
         r"\bemployer\b[^.]{0,160}\bemployee\b"),
        ("employee_before_employer",
         r"\bemployee\b[^.]{0,160}\bemployer\b"),
    ]),
    _cat("employer_name_address", "29(1)(a)", [
        ("employer_and_address",
         r"\bemployer\b[^.]{0,160}\b(address|registered office)\b"),
        ("address_and_employer",
         r"\b(address|registered office)\b[^.]{0,160}\bemployer\b"),
        ("employer_labelled", r"\bemployer\s*:"),
        ("full_name_and_address_of_employer",
         r"full name and address of the employer"),
        ("appoint_at_employer",
         r"\bappoint(?:ed)?\s+(?:you\s+)?(?:at|with|by)\b"),
    ]),
    _cat("job_title_duties", "29(1)(b)", [
        ("job_title", r"\bjob title\b"),
        ("occupation", r"\boccupation\b"),
        ("title_labelled", r"\btitle\s*:"),
        ("duties", r"\bduties\b"),
        ("responsibilities", r"\bresponsibilities\b"),
        ("employed_as", r"\bemployed as\b"),
        ("works_as", r"\bworks as\b"),
        ("position_labelled", r"\bposition\s*:"),
        ("employee_labelled", r"\bemployee\s*:"),
        ("role_labelled", r"\brole\s*:"),
        ("appoint_as",
         r"\bappoint(?:ed)?\s+(?:you\s+)?(?:at\b.{0,80}\s+)?as\s+(?:a|an|the)\b"
         r"|\bappoint(?:ed)?\s+(?:you\s+)?to\s+the\s+position\s+of\b"),
        ("capacity_as", r"\bcapacity\s+(?:of|as)\b"),
    ]),
    _cat("place_of_work", "29(1)(c)", [
        ("place_of_work", r"\bplace of work\b"),
        ("work_at_various_places", r"work at various places"),
        ("required_or_permitted_to_work",
         r"\b(required|permitted) to work\b"),
        ("workplace", r"\bworkplace\b"),
        ("work_location", r"\b(work location|place of employment)\b"),
        ("based_at", r"\bbased at\b"),
    ]),
    _cat("start_date", "29(1)(d)", [
        ("date_employment_began",
         r"date on which (the )?employment (began|begin|begins|commenced|commences)\b"),
        ("employment_began", r"\bemployment (began|commenced|commences) on\b"),
        ("start_date", r"\b(start|commencement) date\b"),
        ("employed_from", r"\bemployed from\b"),
    ]),
    _cat("working_hours", "29(1)(e)", [
        ("ordinary_hours", r"\bordinary hours\b"),
        ("hours_of_work", r"\bhours of work\b"),
        ("working_hours", r"\bworking hours\b"),
        ("hours_per_week", r"\bhours per week\b"),
        ("hours_per_day", r"\bhours per day\b"),
        ("days_of_work", r"\bdays of work\b"),
        ("shift_pattern", r"\bshift (pattern|hours|work)\b"),
    ]),
    _cat("remuneration_wage_rate", "29(1)(f)", [
        ("salary", r"\bsalary\b"),
        ("wage", r"\bwage\b"),
        ("remuneration", r"\bremuneration\b"),
        ("basic_pay_phrase", r"\bbasic (pay|salary|wage)\b"),
        ("rate_of_pay", r"\brate of pay\b"),
        ("method_of_calculating", r"method of calculat\w+"),
    ]),
    _cat("basic_pay_definition", None, [
        ("basic_pay_phrase", r"\bbasic (pay|salary|wage)\b"),
    ]),
    _cat("overtime_rate", "29(1)(g)", [
        ("overtime", r"\bovertime\b"),
    ]),
    _cat("other_cash_payments", "29(1)(h)", [
        ("other_cash_payments", r"\bother (cash )?payments\b"),
        ("other_cash", r"\bany other cash\b"),
        ("allowance", r"\ballowance\b"),
        ("bonus_or_commission", r"\b(bonus|commission)\b"),
    ]),
    _cat("payment_in_kind", "29(1)(i)", [
        ("payment_in_kind", r"\bpayment in kind\b"),
        ("in_kind", r"\bin kind\b"),
        ("accommodation_provided", r"\baccommodation (is )?provided\b"),
    ]),
    _cat("pay_frequency", "29(1)(j)", [
        ("paid_monthly_weekly_etc",
         r"\bpaid (monthly|weekly|daily|fortnightly|every)\b"),
        ("payable_periodically",
         r"\bpayable\s+(?:monthly|weekly|daily|fortnightly|every|on\s+the\s+\d{1,2}(?:st|nd|rd|th)?)\b"),
        ("pay_frequency", r"\bpay (frequency|period|day|date)\b"),
        ("how_frequently_paid", r"frequently remuneration will be paid"),
        ("monthly_in_arrears", r"\bmonthly in arrears\b"),
        ("remuneration_will_be_paid", r"\bremuneration (will be|is) paid\b"),
    ]),
    _cat("leave", "29(1)(l)", [
        ("leave", r"\bleave\b"),
    ]),
    _cat("leave_annual", "29(1)(l)", [
        ("annual_leave", r"\bannual leave\b"),
    ]),
    _cat("leave_sick", "29(1)(l)", [
        ("sick_leave", r"\b(sick leave|sickness leave)\b"),
    ]),
    _cat("leave_maternity_family", "29(1)(l)", [
        ("maternity", r"\bmaternity\b"),
        ("parental_leave", r"\bparental (leave)?\b"),
        ("family_responsibility", r"\bfamily responsibility\b"),
        ("adoption_leave", r"\badoption leave\b"),
    ]),
    _cat("notice_termination", "29(1)(m)", [
        ("notice", r"\bnotice\b"),
        ("termination", r"\bterminat\w+\b"),
        ("resignation", r"\bresign\w*\b"),
    ]),
    _cat("council_sectoral_determination", "29(1)(n)", [
        ("sectoral_determination", r"\bsectoral determination\b"),
        ("council", r"\bcouncil\b"),
        ("bargaining_council", r"\bbargaining council\b"),
    ]),
    _cat("prior_service", "29(1)(o)", [
        ("previous_employer", r"\bprevious employer\b"),
        ("prior_service", r"\b(prior|previous) service\b"),
        ("counts_towards_period",
         r"counts? towards (the |his |her |their )?(period of employment|service)"),
        ("service_with_previous", r"service with a previous (employer|employment)"),
    ]),
    _cat("other_documents_list", "29(1)(p)", [
        ("other_documents", r"\bother documents\b"),
        ("associated_documents",
         r"\b(?:associated|incorporated|attached|applicable)\s+documents\b"),
        ("documents_form_part", r"documents that form part"),
        ("form_part_of_contract", r"form part of (the|this) contract"),
        ("copy_of_each_obtained", r"copy of each may be obtained"),
        ("documents_available_at",
         r"\b(?:codes?|policies|handbook|rules)\b[^.]{0,80}\bavailable\s+at\b"),
        ("annexure_or_appendix", r"\b(annexure|appendix|schedule)\b"),
    ]),
    _cat("deductions", "29(1)(k)", [
        ("deductions", r"\bdeduction"),
    ]),
    _cat("disciplinary_rules_reference", None, [
        ("disciplinary_rules",
         r"\bdisciplin\w+ (rules|procedure|code|policy)\b"),
        ("disciplinary", r"\bdisciplinary\b"),
        ("code_of_conduct", r"\bcode of conduct\b"),
        ("misconduct", r"\bmisconduct\b"),
    ]),
    _cat("probation", None, [
        ("probation", r"(?<!non-)(?<!non )\bprobation(?:ary|er)?\b"),
    ]),
)

_COMPILED = tuple(
    (category, paragraph,
     tuple((label, re.compile(pattern, re.IGNORECASE))
           for label, pattern in patterns))
    for category, paragraph, patterns in _CATEGORIES
)

_MONEY_RE = re.compile(
    r"(?:\bR\s*\d|\bZAR\b|\brand\b|\d+(?:\.\d+)?\s*(?:per|/)\s*"
    r"(?:hour|month|annum|week))",
    re.IGNORECASE,
)
_BASIC_PAY_RE = re.compile(r"\bbasic (pay|salary|wage)\b", re.IGNORECASE)

# ---------------------------------------------------------------------------
# Verified particulars table: BCEA s29(1)(a)-(p) as in the 1997 Gazette text.
# `categories` are classify_clauses categories that count as a *candidate*
# hit for the particular (manual confirmation still required).
# ---------------------------------------------------------------------------

def _particular(letter, rule_id, label, categories, template):
    return {
        "letter": letter,
        "code": f"29(1)({letter})",
        "rule_id": rule_id,
        "label": label,
        "categories": tuple(categories),
        "template": template,
        "verified": True,
    }


PARTICULARS = (
    _particular("a", "contracts:bcea_s29_1_a",
                "full name and address of the employer",
                ("employer_name_address", "parties_employer_employee"),
                "[INSERT employer's full name] [INSERT employer's address]"),
    _particular("b", "contracts:bcea_s29_1_b",
                "name and occupation of the employee, or a brief "
                "description of the work",
                ("job_title_duties", "parties_employer_employee"),
                "[INSERT employee's full name] "
                "[INSERT employee's occupation or a brief description "
                "of the work]"),
    _particular("c", "contracts:bcea_s29_1_c",
                "place of work (and indication if work at various places)",
                ("place_of_work",),
                "[INSERT place of work; indicate if the employee is "
                "required or permitted to work at various places]"),
    _particular("d", "contracts:bcea_s29_1_d",
                "date on which the employment began",
                ("start_date",),
                "[INSERT date on which the employment began]"),
    _particular("e", "contracts:bcea_s29_1_e",
                "ordinary hours of work and days of work",
                ("working_hours",),
                "[INSERT ordinary hours of work and days of work]"),
    _particular("f", "contracts:bcea_s29_1_f",
                "wage, or rate and method of calculating wages",
                ("remuneration_wage_rate", "basic_pay_definition"),
                "[INSERT wage, or rate and method of calculating wages; "
                "state any basic-pay definition relied on only if "
                "confirmed by the user]"),
    _particular("g", "contracts:bcea_s29_1_g",
                "rate of pay for overtime work",
                ("overtime_rate",),
                "[INSERT rate of pay for overtime work]"),
    _particular("h", "contracts:bcea_s29_1_h",
                "any other cash payments the employee is entitled to",
                ("other_cash_payments",),
                "[INSERT any other cash payments the employee is "
                "entitled to, or state 'none' only if confirmed]"),
    _particular("i", "contracts:bcea_s29_1_i",
                "any payment in kind and its value",
                ("payment_in_kind",),
                "[INSERT any payment in kind the employee is entitled "
                "to and its value, or state 'none' only if confirmed]"),
    _particular("j", "contracts:bcea_s29_1_j",
                "how frequently remuneration will be paid",
                ("pay_frequency",),
                "[INSERT how frequently remuneration will be paid]"),
    _particular("k", "contracts:bcea_s29_1_k",
                "any deductions to be made from remuneration",
                ("deductions",),
                "[INSERT any deductions to be made from remuneration, "
                "or state 'none' only if confirmed]"),
    _particular("l", "contracts:bcea_s29_1_l",
                "leave to which the employee is entitled",
                ("leave", "leave_annual", "leave_sick",
                 "leave_maternity_family"),
                "[INSERT leave entitlement, by type only as confirmed "
                "by the user]"),
    _particular("m", "contracts:bcea_s29_1_m",
                "period of notice to terminate employment, or the "
                "termination date if employment is for a specified period",
                ("notice_termination",),
                "[INSERT notice period required to terminate employment, "
                "or the date employment terminates if for a specified "
                "period]"),
    _particular("n", "contracts:bcea_s29_1_n",
                "description of any council or sectoral determination "
                "covering the employer's business",
                ("council_sectoral_determination",),
                "[INSERT description of any council or sectoral "
                "determination covering the employer's business, or "
                "state 'none' only if confirmed as applicable]"),
    _particular("o", "contracts:bcea_s29_1_o",
                "period of employment with a previous employer that "
                "counts towards the period of employment",
                ("prior_service",),
                "[INSERT any previous-employer service that counts "
                "towards the period of employment, or state 'none' "
                "only if confirmed]"),
    _particular("p", "contracts:bcea_s29_1_p",
                "list of other documents forming part of the contract, "
                "and where a copy of each may be obtained",
                ("other_documents_list",),
                "[INSERT list of other documents forming part of the "
                "contract and a reasonably accessible place where a "
                "copy of each may be obtained]"),
)

# Classify-only categories: no verified BCEA s29 paragraph is cited for
# these in this module. Legal requirement status: unverified here.
EXTRA_CATEGORIES = (
    {
        "category": "disciplinary_rules_reference",
        "rule_id": "contracts:disciplinary_rules_reference_candidate",
        "label": "reference to disciplinary rules/policy",
        "template": "[INSERT reference to the disciplinary rules or "
                    "policy document relied on, and where a copy may "
                    "be obtained \u2014 insert only as confirmed by "
                    "the user]",
        "verified": False,
    },
    {
        "category": "probation",
        "rule_id": "contracts:probation_candidate",
        "label": "probation terms",
        "template": "[INSERT probation terms, if any, only as "
                    "confirmed by the user]",
        "verified": False,
    },
)

# ---------------------------------------------------------------------------
# Extract normalisation (Agent 10 ingest dict, plain text, or fallbacks)
# ---------------------------------------------------------------------------

def _is_truthy(value):
    if value is True:
        return True
    if isinstance(value, str):
        return value.strip().lower() in {"true", "yes", "1"}
    return bool(value)


def _scan_suspected(extract, pages):
    """Scan suspicion from top-level flag, warnings, or per-page flags."""
    if isinstance(extract, dict):
        if _is_truthy(extract.get("is_scan_suspected")):
            return True
        for warning in extract.get("warnings") or ():
            if "scan" in str(warning).lower():
                return True
    for page in pages:
        if _is_truthy(page.get("is_scan_suspected")) or _is_truthy(
                page.get("scan_suspected")):
            return True
    return False


def _normalise_extract(extract):
    """Return (pages, scan_suspected).

    pages: list of {"page_no": int, "text": str}.
    Accepts: ingest dict {"pages": [{"page_no", "text"}, ...], ...},
    a dict with a top-level "text", or a plain string (one page, page 1;
    if it has no blank lines, non-empty lines are the paragraphs).
    """
    if extract is None:
        return [], False
    if isinstance(extract, str):
        return [{"page_no": 1, "text": extract}], False
    if not isinstance(extract, dict):
        raise TypeError(
            "extract must be a dict like "
            "{pages:[{page_no,text}],warnings,is_scan_suspected} "
            "or a plain string")
    pages = []
    raw_pages = extract.get("pages")
    if raw_pages is None and extract.get("text") is not None:
        raw_pages = [{"page_no": extract.get("page_no", 1),
                      "text": extract.get("text") or ""}]
    for idx, raw in enumerate(raw_pages or ()):
        if isinstance(raw, dict):
            try:
                page_no = int(raw.get("page_no", idx + 1))
            except (TypeError, ValueError):
                page_no = idx + 1
            pages.append({
                "page_no": page_no,
                "text": str(raw.get("text") or ""),
                "is_scan_suspected": raw.get("is_scan_suspected"),
                "scan_suspected": raw.get("scan_suspected"),
            })
        elif raw is not None:
            pages.append({"page_no": idx + 1, "text": str(raw)})
    return pages, _scan_suspected(extract, pages)


_CLAUSE_START_RE = re.compile(
    r"^(?:"
    r"(?:clause|section|article|part)\s+\d+(?:\.\d+)*\b"
    r"|\d+(?:\.\d+)*[.):]\s+\S"
    r"|\([a-z0-9]{1,3}\)\s+\S"
    r"|[a-z][.)]\s+\S"
    r"|[-*\u2022\u2013\u2014]\s+\S"
    r"|[A-Z][A-Za-z0-9 &/(),'\u2019-]{1,40}:\s+\S"
    r")",
    re.IGNORECASE,
)
_HEADING_ONLY_RE = re.compile(r"^[A-Z][A-Z0-9 &/(),'\u2019-]{2,60}:?$")


def _split_structured_block(block, lines_fallback=False):
    """Split a blank-line-delimited block into distinct clauses without losing text.

    Splits on numbered clauses, bulleted items, lettered sub-clauses,
    ``Clause N`` headings, ``Label: value`` particulars, and standalone
    newline-separated sentences (when the preceding line ends with sentence
    punctuation and the next starts with a capital letter/digit). Short
    heading-only lines stay attached to the following clause line so heading
    context is preserved. Ordinary wrapped prose lines stay merged.
    """
    lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
    if len(lines) <= 1:
        return lines
    if lines_fallback:
        return lines
    chunks = []
    cur = []
    prev_was_heading = False
    for line in lines:
        is_heading = bool(_HEADING_ONLY_RE.match(line)) and not re.search(
            r"\.\s*$", line
        )
        starts_clause = bool(_CLAUSE_START_RE.match(line))
        prev_ended_sentence = bool(cur and re.search(r"[.;:]\s*$", cur[-1]))
        new_sentence_line = bool(
            prev_ended_sentence
            and not prev_was_heading
            and re.match(r"^[A-Z0-9\"'\u201c\u2018]", line)
        )
        if cur and not prev_was_heading and (starts_clause or is_heading or new_sentence_line):
            chunks.append(" ".join(" ".join(cur).split()))
            cur = [line]
        else:
            cur.append(line)
        prev_was_heading = is_heading and len(line) <= 60
    if cur:
        chunks.append(" ".join(" ".join(cur).split()))
    return chunks


def _paragraphs(text, lines_fallback=False):
    """Paragraph/clause texts (whitespace-collapsed) for one page.

    Blank-line blocks are split first. Within each block, structured clause
    markers (numbered, lettered, bulleted, ``Clause N``, ``Label: value``,
    heading+body, and standalone newline-separated particulars) are cleanly
    segmented for both dict (ingest) extracts and plain-string inputs while
    keeping ordinary wrapped prose lines merged.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    raw_blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    use_lines_fallback = lines_fallback and len(raw_blocks) == 1 and "\n" in raw_blocks[0]
    blocks = []
    for block in raw_blocks:
        if "\n" in block:
            blocks.extend(_split_structured_block(block, use_lines_fallback))
        else:
            blocks.append(" ".join(block.split()))
    return [b for b in blocks if b]


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------

def classify_clauses(extract):
    """Deterministic candidate clauses with locators.

    ``extract`` is an Agent-10 ingest dict
    ``{"pages": [{"page_no", "text"}], "warnings", "is_scan_suspected"}``
    or a plain string. Returns a list of candidate dicts, each with
    ``category``, ``text``, ``page_no``, ``paragraph_index`` (0-based
    within the page), ``paragraph_no`` (1-based, human locator),
    ``locator`` ("p.<page> para <paragraph_no>"),
    ``bcea_paragraph_candidate`` (e.g. "29(1)(c)", or None when no
    verified s29 paragraph is cited for the category),
    ``matched_patterns`` (pattern labels), and always
    ``confidence="candidate_unconfirmed"``. Remuneration candidates
    also carry ``has_monetary_amount_or_rate`` and
    ``basic_pay_phrase_present`` booleans. Ordered by page, paragraph,
    then category definition order; one candidate per category per
    paragraph.
    """
    pages, _scan = _normalise_extract(extract)
    lines_fallback = isinstance(extract, str)
    candidates = []
    for page in pages:
        for para_idx, para_text in enumerate(
                _paragraphs(page["text"], lines_fallback)):
            for category, paragraph_ref, patterns in _COMPILED:
                matched = [label for label, rx in patterns
                           if rx.search(para_text)]
                if not matched:
                    continue
                candidate = {
                    "category": category,
                    "text": para_text,
                    "page_no": page["page_no"],
                    "paragraph_index": para_idx,
                    "paragraph_no": para_idx + 1,
                    "locator": f"p.{page['page_no']} para {para_idx + 1}",
                    "bcea_paragraph_candidate": paragraph_ref,
                    "matched_patterns": matched,
                    "confidence": "candidate_unconfirmed",
                }
                if category in ("remuneration_wage_rate",
                                "basic_pay_definition"):
                    candidate["has_monetary_amount_or_rate"] = bool(
                        _MONEY_RE.search(para_text))
                    candidate["basic_pay_phrase_present"] = bool(
                        _BASIC_PAY_RE.search(para_text))
                candidates.append(candidate)
    return candidates


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------

def _source_refs(particular):
    return [{
        "source_id": SOURCE_ID,
        "section": f"BCEA s{particular['code']}",
        "locator": SOURCE_LOCATOR,
    }]


def _exception_applies(facts):
    """Explicit s28(2) exception facts for s29(1)(n),(o),(p)."""
    if _is_truthy(facts.get("is_domestic_worker")):
        return "is_domestic_worker stated in facts"
    count = facts.get("employer_employee_count",
                      facts.get("employee_count"))
    if count is not None:
        try:
            if int(count) < 5:
                return "employer_employee_count < 5 stated in facts"
        except (TypeError, ValueError):
            pass
    return None


_RATE_KEYS = (
    "hourly_rate", "wage_rate", "rate_of_pay", "remuneration_rate",
    "ordinary_hourly_rate", "pay_rate", "basic_pay_amount",
    "salary_amount", "monthly_wage", "wage_amount",
)
_PAY_RESULT_KEYS = (
    "pay_module_results", "pay_findings", "pay_check_results",
    "pay_results",
)


def _pay_finding(facts):
    """Delegated pay cross-check note, or None if no rate info in facts."""
    rate_keys = [k for k in _RATE_KEYS
                 if facts.get(k) is not None and facts.get(k) != ""]
    supplied = None
    for key in _PAY_RESULT_KEYS:
        if facts.get(key):
            supplied = facts[key]
            break
    if not rate_keys and supplied is None:
        return None
    inputs = {"rate_facts_present": ",".join(rate_keys) or "pay_results_only"}
    if supplied is None:
        return finding(
            "contracts:pay_amount_crosscheck_delegated",
            RULE_VERSION, "unknown",
            "Rate information was supplied in facts, but no "
            "pay-module result was supplied. Wage/minimum-wage "
            "sufficiency is delegated to the pay module; this module "
            "does not reimplement it and does not assess the rate here "
            "\u2014 obtain the pay-module result before any pay conclusion.",
            source_refs=[], inputs=inputs,
            missing=["pay_module_result"],
            remediation="Run the pay/time checker (pay module) and "
                        "pass its findings in facts under "
                        "pay_module_results; this module does not "
                        "reimplement the national minimum wage.")
    results = supplied if isinstance(supplied, (list, tuple)) else [supplied]
    summaries = []
    for item in results:
        if isinstance(item, dict):
            summaries.append(
                f"{item.get('rule_id', '?')}:{item.get('status', '?')}")
        else:
            summaries.append(str(item))
    inputs["pay_module_results_supplied"] = ";".join(summaries)
    return finding(
        "contracts:pay_amount_crosscheck_delegated",
        RULE_VERSION, "manual_review",
        "Rate information was supplied in facts. Wage/minimum-wage "
        "sufficiency is delegated to the pay module and is not "
        "re-assessed here. Pay-module result(s) supplied in facts: "
        + ("; ".join(summaries) or "none described")
        + ". Read any pay conclusion from those results, not from "
          "this contract screen.",
        source_refs=[], inputs=inputs,
        remediation="Confirm the pay-module results cover the "
                    "applicable rate, category and dates; this "
                    "module makes no wage-sufficiency claim.")


def audit_contract(extract, facts=None):
    """Screen extracted contract text against verified BCEA s29(1) list.

    ``extract`` as for :func:`classify_clauses`. ``facts`` is a plain
    dict (or None) with optional keys: ``is_scan_suspected``,
    ``employer_employee_count`` / ``employee_count``,
    ``is_domestic_worker``, and pay rate keys / ``pay_module_results``
    (see module docstring; pay amounts are delegated, never assessed).

    Returns findings (``app.core.findings.finding`` dicts): one per
    BCEA s29(1)(a)-(p) particular, one per classify-only extra
    category (disciplinary-rules reference, probation; source_refs
    empty, requirement unverified in this module), and \u2014 only if
    facts contain rate information \u2014 one delegated pay cross-check
    finding. Candidate-found particulars are ``manual_review``;
    missing-without-scan are ``potential_concern``; missing-with-scan
    (or no extracted text) are ``unknown``. A keyword hit is never a
    legal/compliance conclusion.
    """
    if facts is None:
        facts = {}
    if not isinstance(facts, dict):
        raise TypeError("facts must be a plain dict or None")
    facts = copy.deepcopy(facts)  # never mutate/read-through caller's dict

    pages, scan = _normalise_extract(extract)
    scan = scan or _is_truthy(facts.get("is_scan_suspected"))
    candidates = classify_clauses(extract)
    has_text = any(page["text"].strip() for page in pages)

    by_category = {}
    for cand in candidates:
        by_category.setdefault(cand["category"], []).append(cand)

    exception_reason = _exception_applies(facts)
    findings = []

    for particular in PARTICULARS:
        letter = particular["letter"]
        hits = [c for cat in particular["categories"]
                for c in by_category.get(cat, ())]
        # Dedupe by locator+category deterministically (page, para, cat).
        seen = set()
        unique_hits = []
        for hit in sorted(hits, key=lambda c: (c["page_no"],
                                                c["paragraph_index"],
                                                c["category"])):
            key = (hit["category"], hit["page_no"], hit["paragraph_index"])
            if key not in seen:
                seen.add(key)
                unique_hits.append(hit)
        inputs = {
            "particular": f"BCEA s{particular['code']}",
            "verification": _VERIFICATION_NOTE,
            "candidate_categories": ",".join(
                sorted({c["category"] for c in unique_hits})),
            "candidate_locators": ",".join(
                c["locator"] for c in unique_hits[:10]),
        }
        if particular["code"] == "29(1)(l)":
            inputs["leave_subtype_candidates"] = ",".join(sorted({
                c["category"] for c in unique_hits
                if c["category"].startswith("leave_")}))
        if particular["code"] == "29(1)(f)":
            inputs["basic_pay_phrase_present"] = str(any(
                c.get("basic_pay_phrase_present") for c in unique_hits))

        if (letter in ("n", "o", "p") and exception_reason):
            refs = _source_refs(particular) + [{
                "source_id": SOURCE_ID,
                "section": "BCEA s28(2)",
                "locator": SOURCE_LOCATOR,
            }]
            inputs["exception_facts"] = exception_reason
            findings.append(finding(
                particular["rule_id"], RULE_VERSION, "not_applicable",
                f"Facts state an s28(2) exception condition "
                f"({exception_reason}); on the verified 1997 text, "
                f"s29(1)({letter}) does not apply in that situation. "
                f"Confirm the fact and current applicability manually "
                f"\u2014 this screen makes no broader legal claim.",
                source_refs=refs, inputs=inputs,
                remediation="Confirm the exception fact on source "
                            "documents; do not rely on this screen "
                            "alone."))
            continue

        if unique_hits:
            first = unique_hits[0]
            findings.append(finding(
                particular["rule_id"], RULE_VERSION, "manual_review",
                f"Candidate found in extracted text at "
                f"{first['locator']} (classification "
                f"candidate_unconfirmed). Presence of a candidate clause is "
                f"NOT a legal or compliance conclusion and does NOT verify "
                f"that the clause is complete, lawful or enforceable: "
                f"{particular['label']}. Confirm wording and substantive "
                f"statutory minimums manually.",
                source_refs=_source_refs(particular), inputs=inputs,
                missing=["user_confirmation_of_candidate_classification",
                         "manual_check_that_clause_states_particular",
                         "applicability_check"],
                remediation="Confirm/correct the candidate "
                            "classification, read the located clause, "
                            "check substantive statutory minimums, and "
                            "use propose_amendment() only for an "
                            "editable draft if a change is needed."))
        elif not has_text:
            findings.append(finding(
                particular["rule_id"], RULE_VERSION, "unknown",
                f"No extracted text was supplied, so a candidate for "
                f"{particular['label']} cannot be located or ruled "
                f"out (unknown \u2014 not absent-and-compliant).",
                source_refs=_source_refs(particular), inputs=inputs,
                missing=["extracted_text"],
                remediation="Supply extracted text (or a transcription "
                            "of scanned pages) and rerun."))
        elif scan:
            findings.append(finding(
                particular["rule_id"], RULE_VERSION, "unknown",
                f"Candidate {particular['label']} "
                f"{_NOT_FOUND_PHRASE}. Scan-suspected material is "
                f"present in the supplied extract, so absence cannot "
                f"be concluded (unknown \u2014 neither compliant nor "
                f"a breach finding).",
                source_refs=_source_refs(particular), inputs=inputs,
                missing=["reliable_text_or_manual_check_of_scanned_pages"],
                remediation="Transcribe/check scanned pages manually, "
                            "then rerun; do not treat the clause as "
                            "absent."))
        else:
            findings.append(finding(
                particular["rule_id"], RULE_VERSION, "potential_concern",
                f"Candidate {particular['label']} "
                f"{_NOT_FOUND_PHRASE}: no candidate was located in "
                f"the extracted text supplied (no scan was suspected "
                f"in that extract). This prompts a manual check only "
                f"\u2014 it is not a finding of legal non-compliance; "
                f"the particular may be in an unextracted attachment, "
                f"a separate document, or subject to an exception.",
                source_refs=_source_refs(particular), inputs=inputs,
                missing=[f"candidate_clause_for_s29_1_{letter}"],
                remediation="Confirm manually whether the particular "
                            "is stated elsewhere; if truly absent, "
                            "consider an editable proposal via "
                            "propose_amendment() and qualified review."))

    for extra in EXTRA_CATEGORIES:
        hits = by_category.get(extra["category"], [])
        inputs = {
            "particular": extra["label"],
            "verification": "unverified_no_s29_citation_in_this_module",
            "candidate_categories": extra["category"],
            "candidate_locators": ",".join(
                c["locator"] for c in hits[:10]),
        }
        if hits:
            status, missing = "manual_review", [
                "user_confirmation_of_candidate_classification",
                "verified_legal_basis_for_requirement"]
            if extra["category"] == "probation":
                explanation = (
                    f"Candidate probation wording found in extracted text at "
                    f"{hits[0]['locator']} (classification "
                    f"candidate_unconfirmed). Probation is optional and not "
                    f"listed in BCEA s29(1); if probation applies, review "
                    f"duration, guidance, evaluation and suitability rules "
                    f"under the Code of Practice: Dismissal (Gazette 53294, "
                    f"effective 4 September 2025). Presence of this clause "
                    f"is NOT a legal or compliance conclusion.")
            else:
                explanation = (
                    f"Candidate found in extracted text at "
                    f"{hits[0]['locator']} (classification "
                    f"candidate_unconfirmed). No BCEA s29 particular is "
                    f"cited for {extra['label']} in this module and its "
                    f"legal requirement is unverified here; presence of "
                    f"the candidate is not a legal conclusion.")
        elif not has_text:
            status, missing = "unknown", ["extracted_text"]
            explanation = (
                f"No extracted text was supplied, so a candidate for "
                f"{extra['label']} cannot be located or ruled out.")
        elif scan:
            status, missing = "unknown", [
                "reliable_text_or_manual_check_of_scanned_pages"]
            explanation = (
                f"Candidate {extra['label']} {_NOT_FOUND_PHRASE}. "
                f"Scan-suspected material is present, so absence cannot "
                f"be concluded (unknown). No verified s29 citation is "
                f"made for this category.")
        elif extra["category"] == "probation":
            status, missing = "not_applicable", []
            explanation = (
                "No probation clause was located in the extracted text. "
                "Probation is optional — it is not a mandatory written "
                "particular under BCEA s29(1) — so absence is not flagged "
                "as a missing requirement on a permanent contract. Confirm "
                "manually if any probation term appears in a separate "
                "offer letter or policy.")
        else:
            status, missing = "potential_concern", [
                f"candidate_clause_for_{extra['category']}"]
            explanation = (
                f"Candidate {extra['label']} {_NOT_FOUND_PHRASE} and "
                f"no scan was suspected in the supplied extract. "
                f"Confirm manually whether such a reference is "
                f"required or located in a separate policy/document; "
                f"no verified s29 citation is made for this category "
                f"and this is not a legal conclusion.")
        findings.append(finding(
            extra["rule_id"], RULE_VERSION, status, explanation,
            source_refs=[], inputs=inputs, missing=missing,
            remediation="Confirm manually; obtain a verified source "
                        "before treating this category as legally "
                        "required or legally sufficient."))

    findings.extend(_substantive_boundary_findings(pages, has_text))

    pay = _pay_finding(facts)
    if pay is not None:
        findings.append(pay)
    return findings


# ---------------------------------------------------------------------------
# Substantive-lawfulness boundary and non-conclusive textual risk cues
# ---------------------------------------------------------------------------

_BCEA_S20_LOCATOR = (
    "Government Gazette 18491, 5 December 1997, BCEA s20(2) "
    "(PDF p.12 of 40 in BCEA-75-1997.pdf)"
)
_BCEA_S9_LOCATOR = (
    "Government Gazette 18491, 5 December 1997, BCEA ss6-9 "
    "(PDF pp.7-8 of 40 in BCEA-75-1997.pdf)"
)
_NMWA_S5_LOCATOR = (
    "Government Gazette 42060, 27 November 2018, NMWA s5(1)(b)-(c) "
    "(printed p.10, PDF p.10 of 21 in NMW-Act-9-2018.pdf)"
)

_ANNUAL_LEAVE_DAYS_RE = re.compile(
    r"annual\s+leave[^.;\n]{0,80}?(\d{1,2})\s*(working|consecutive|calendar)?\s*days",
    re.IGNORECASE,
)
_ANNUAL_LEAVE_DAYS_BEFORE_RE = re.compile(
    r"(\d{1,2})\s*(working|consecutive|calendar)?\s*days\s+(?:paid\s+)?annual\s+leave",
    re.IGNORECASE,
)
_ORDINARY_HOURS_WEEK_RE = re.compile(
    r"(\d{1,3}(?:\.\d+)?)\s*(?:ordinary\s+)?hours\s*(?:per\s+week|/\s*week|weekly)",
    re.IGNORECASE,
)
_ORDINARY_HOURS_DAY_RE = re.compile(
    r"(\d{1,2}(?:\.\d+)?)\s*ordinary\s+hours\s*(?:per\s+day|/\s*day|daily)",
    re.IGNORECASE,
)
_TIPS_NMW_RE = re.compile(
    r"\b(?:tips?|gratuities)\b[^\n]{0,180}\b(?:minimum\s+wage|nmw|satisfy|offset|count\s+toward)",
    re.IGNORECASE,
)
_VARIATION_RE = re.compile(
    r"\b(?:reduction\s+of\s+(?:hours|remuneration|salary|wages?)"
    r"|hours\s+(?:are|will\s+be)\s+reduced"
    r"|salary\s+is\s+(?:adjusted|reduced)"
    r"|no\s+amendment[^\n]{0,140}\bvalid\s+unless)\b",
    re.IGNORECASE,
)


def _substantive_boundary_findings(pages, has_text):
    """Add explicit substantive-lawfulness boundary and non-conclusive risk cues."""
    if not has_text:
        return [finding(
            "contracts:substantive_lawfulness_scope", RULE_VERSION, "unknown",
            "No extracted text was supplied. This tool checks BCEA s29(1) "
            "written-particulars presence only and never certifies "
            "substantive lawfulness or enforceability.",
            source_refs=[], missing=["extracted_text"],
            remediation="Supply extracted text and seek separate review of "
                        "substantive statutory minimums.")]
    out = [finding(
        "contracts:substantive_lawfulness_scope", RULE_VERSION, "manual_review",
        "Presence screening only — NOT substantive-lawfulness certification. "
        "This audit checks whether candidate BCEA s29(1) written particulars "
        "appear in the supplied text. A detected clause does NOT mean the "
        "term is lawful, enforceable, or complete. Check statutory minimums "
        "separately (hours/threshold and minimum-wage/sectoral exclusions in "
        "the wage checker; leave, deductions, notice and variation rules "
        "with qualified review). Missing wording in one document does not "
        "void the employment contract or prove non-compliance if stated "
        "elsewhere, and BCEA s28(1) excludes employees working under 24 "
        "hours per month from Chapter 4.",
        source_refs=[{
            "source_id": SOURCE_ID,
            "section": "BCEA ss28-29",
            "locator": SOURCE_LOCATOR,
        }],
        inputs={"screening_scope": "written_particulars_presence_only",
                "substantive_lawfulness_certified": "false"},
        remediation="Verify substantive statutory floors separately before "
                    "relying on any clause.")]

    full_text = "\n".join(p["text"] for p in pages)
    leave_hit = None
    for rx in (_ANNUAL_LEAVE_DAYS_BEFORE_RE, _ANNUAL_LEAVE_DAYS_RE):
        for m in rx.finditer(full_text):
            days = int(m.group(1))
            kind = (m.group(2) or "").lower()
            if (kind == "working" and days < 15) or (
                kind in ("", "consecutive", "calendar") and days < 21
            ):
                leave_hit = m.group(0)
                break
        if leave_hit:
            break
    if leave_hit:
        out.append(finding(
            "contracts:substantive_cue_leave", RULE_VERSION, "manual_review",
            f"Potential substantive review cue (non-conclusive): text mentions "
            f"\"{leave_hit}\". BCEA s20(2) sets a floor of at least 21 "
            f"consecutive days' annual leave per cycle (typically 15 working "
            f"days on a 5-day week) or agreed 1-in-17 accrual. Detecting a "
            f"leave clause for s29(1)(l) does NOT confirm the entitlement is "
            f"lawful. Verify full cycle, working-day basis and any applicable "
            f"exclusions manually.",
            source_refs=[{
                "source_id": SOURCE_ID,
                "section": "BCEA s20(2)",
                "locator": _BCEA_S20_LOCATOR,
            }],
            inputs={"cue_excerpt": leave_hit[:120]},
            remediation="Verify annual leave entitlement against BCEA s20 and "
                        "confirm whether the stated figure is working or "
                        "consecutive days."))

    hours_hit = None
    for m in _ORDINARY_HOURS_WEEK_RE.finditer(full_text):
        if float(m.group(1)) > 45:
            hours_hit = m.group(0)
            break
    if not hours_hit:
        for m in _ORDINARY_HOURS_DAY_RE.finditer(full_text):
            if float(m.group(1)) > 9:
                hours_hit = m.group(0)
                break
    if hours_hit:
        out.append(finding(
            "contracts:substantive_cue_hours", RULE_VERSION, "manual_review",
            f"Potential substantive review cue (non-conclusive): text mentions "
            f"\"{hours_hit}\". Where BCEA s9(1) applies (check earnings "
            f"threshold under s6(3) and statutory exceptions/variations first), "
            f"default limits are 45 ordinary hours/week and 9/day (<=5 days) "
            f"or 8/day (>5 days). Detecting a working-hours clause for "
            f"s29(1)(e) does NOT establish compliance.",
            source_refs=[{
                "source_id": SOURCE_ID,
                "section": "BCEA ss6-9",
                "locator": _BCEA_S9_LOCATOR,
            }],
            inputs={"cue_excerpt": hours_hit[:120]},
            remediation="Run the working-hours & earnings-threshold check "
                        "with full roster, earnings-composition and scope facts."))

    tips_m = _TIPS_NMW_RE.search(full_text)
    if tips_m:
        out.append(finding(
            "contracts:substantive_cue_wage_exclusions", RULE_VERSION,
            "manual_review",
            f"Potential substantive review cue (non-conclusive): text mentions "
            f"tips/gratuities alongside minimum-wage terms. Under NMWA "
            f"s5(1)(b)-(c), gratuities (including tips, bonuses or gifts) and "
            f"payments in kind are excluded from the National Minimum Wage "
            f"calculation. Detecting remuneration wording does NOT verify "
            f"minimum-wage compliance.",
            source_refs=[{
                "source_id": "NMW-Act-9-2018",
                "section": "NMWA s5(1)(b)-(c)",
                "locator": _NMWA_S5_LOCATOR,
            }],
            inputs={"cue_excerpt": tips_m.group(0)[:120]},
            remediation="Screen the cash ordinary-hour rate excluding tips, "
                        "allowances and benefits in kind, and verify sectoral "
                        "determinations (e.g. hospitality)."))

    var_m = _VARIATION_RE.search(full_text)
    if var_m:
        out.append(finding(
            "contracts:substantive_cue_variation", RULE_VERSION,
            "manual_review",
            "Potential substantive review cue (non-conclusive): text references "
            "a reduction of hours/remuneration or a non-variation restriction. "
            "Unilateral changes to core contractual terms may breach contract "
            "or statute even if the resulting hourly rate still exceeds the "
            "national minimum wage. Obtain qualified legal review before "
            "changing hours or remuneration.",
            source_refs=[],
            inputs={"cue_excerpt": var_m.group(0)[:120],
                    "verification": "cue_only_unverified_contract_variation_law"},
            remediation="Check non-variation clauses, obtain genuine written "
                        "mutual consent, or seek advice on lawful consultation "
                        "processes (e.g. LRA s189)."))
    return out


# ---------------------------------------------------------------------------
# Proposed amendments (editable draft strings; originals never modified)
# ---------------------------------------------------------------------------

def _rule_template(rule, clause_category):
    """(template_text, label, verified_source_note) for a rule/category."""
    by_code = {p["code"]: p for p in PARTICULARS}
    by_letter = {p["letter"]: p for p in PARTICULARS}
    by_id = {p["rule_id"]: p for p in PARTICULARS}
    by_category = {}
    for particular in PARTICULARS:
        for cat in particular["categories"]:
            by_category.setdefault(cat, particular)
    extra_by_category = {e["category"]: e for e in EXTRA_CATEGORIES}
    extra_by_id = {e["rule_id"]: e for e in EXTRA_CATEGORIES}

    key = ""
    if isinstance(rule, dict):
        key = str(rule.get("rule_id") or rule.get("category")
                  or rule.get("particular") or rule.get("code") or "")
    elif rule is not None:
        key = str(rule)
    key_norm = key.strip().lower().replace(" ", "_")
    code_norm = key.strip().lower().replace("bcea_s", "29").replace("_", "")

    particular = (by_id.get(key) or by_id.get(key_norm)
                  or by_code.get(key.strip())
                  or by_category.get(extra_by_category.get(key_norm, {})
                                     .get("category", ""))
                  or by_category.get(key_norm)
                  or by_category.get(clause_category))
    if particular is None and len(code_norm) in (7, 8):
        # e.g. "29(1)(m)", "s29(1)(m)", "29_1_m"
        letter = code_norm[-2] if code_norm.endswith(")") else code_norm[-1]
        particular = by_letter.get(letter)
    if particular is not None:
        return (particular["template"], particular["label"],
                f"BCEA s{particular['code']} \u2014 {SOURCE_LOCATOR} "
                f"({ _VERIFICATION_NOTE})")
    extra = (extra_by_id.get(key) or extra_by_id.get(key_norm)
             or extra_by_category.get(key_norm)
             or extra_by_category.get(clause_category or ""))
    if extra is not None:
        return (extra["template"], extra["label"],
                "unverified in this module \u2014 no BCEA s29 citation "
                "is made for this category")
    return ("[INSERT proposed clause text addressing: "
            f"{key or clause_category or 'the identified gap'} \u2014 "
            "complete only with user-confirmed facts]",
            key or clause_category or "unspecified gap",
            "unverified \u2014 rule not recognised by this module; "
            "no source citation is made")


def propose_amendment(clause, rule):
    """Return an EDITABLE PROPOSED/UNREVIEWED draft string.

    ``clause`` may be the original clause text (str), a candidate dict
    from :func:`classify_clauses`, or None/empty for a missing clause.
    ``rule`` may be a particular code ("29(1)(m)"), letter, rule_id,
    category name, or a finding/rule dict. The returned string is a
    new draft marked PROPOSED and UNREVIEWED, with bracketed
    placeholders for facts only the user can supply (no invented
    names, amounts or dates). The original clause/text/dict is never
    modified; any original text is reproduced verbatim in a
    "for reference only" section.
    """
    clause_category = None
    original_text = ""
    if isinstance(clause, dict):
        clause_category = clause.get("category")
        original_text = str(clause.get("text") or "").strip()
    elif clause is not None:
        original_text = str(clause).strip()
    # Snapshot before building anything; we only read from `clause`.
    original_snapshot = copy.deepcopy(original_text)

    template, label, source_note = _rule_template(rule, clause_category)
    lines = [
        "PROPOSED / UNREVIEWED \u2014 EDITABLE DRAFT",
        "Not legal advice. Do not use as a final contract clause "
        "without manual confirmation of every bracketed placeholder "
        "and qualified review as needed.",
        "",
    ]
    if original_snapshot:
        lines += [
            f"Proposed replacement clause for review ({label}):",
            template,
            "",
            "Original clause (for reference only, unchanged):",
            original_snapshot,
        ]
    else:
        lines += [
            f"Proposed new clause for review ({label}):",
            template,
        ]
    lines += [
        "",
        "Reviewer note: confirm whether this clause is required and "
        "complete on the actual facts, then edit the placeholders "
        "above. This proposal does not assess wages, rates or leave "
        "entitlements.",
        f"Source note: {source_note}.",
        "Original-unchanged note: this draft was generated without "
        "modifying the original clause or extract.",
    ]
    return "\n".join(lines)
