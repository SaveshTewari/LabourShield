"""Guided (novice) UI — Agent 15 owned router.

Self-contained FastAPI router the lead mounts in ``app/main.py``::

    from app.ui.guided import router
    app.include_router(router)

Design limits (honest scope for this slice):
- No persistence, no database, no rule engine calls. POST handlers only
  echo a structured summary of what was entered on that page, so the user
  can check it. Nothing is presented as a legal finding.
- Forms use the native default encoding (application/x-www-form-urlencoded)
  and the body is parsed with the standard library only. That avoids
  needing the ``python-multipart`` package, which is not in
  requirements.txt (Starlette's ``Request.form()`` asserts on it).
- Templates are rendered with a Jinja2 ``Environment(autoescape=True)``.
  User-entered values are passed as plain strings and are always escaped.
  Only authored UI strings (from ``app.ui.strings`` / literals in this
  module) are wrapped in ``Markup`` so apostrophes such as the one in
  "I don't know" survive as text; user data is never marked safe.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping
from urllib.parse import parse_qsl

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader
from markupsafe import Markup

from app.ui.workspace import WAGE_FIELDS
from app.modules.pay.sources import wage_finding, working_time_findings
from app.rules import pay

from .strings import t

router = APIRouter(prefix="/guided", tags=["guided"])

_TEMPLATES_DIR = Path(__file__).resolve().parent / "templates" / "guided"
_env = Environment(loader=FileSystemLoader(_TEMPLATES_DIR), autoescape=True)

UNKNOWN_LABEL = "I don't know"
NOT_GIVEN = "Not given — I don't know"
NOT_WRITTEN = "Not written — unknown is a valid answer"

# Card catalogue for the guided home page. Titles come from strings.py keyed
# labels; descriptions are authored here and include the short task wording.
CARDS: list[dict[str, str]] = [
    {
        "href": "/guided/journey/warning",
        "title_key": "solve_problem",
        "description": (
            "I have a workplace problem and don't know where to start. "
            "Describe what happened in plain words — your note is not proof."
        ),
    },
    {
        "href": "/guided/journey/contract_help",
        "title_key": "check_contract",
        "description": "I need help understanding my employment contract or a policy.",
    },
    {
        "href": "/guided/journey/underpaid",
        "title_key": "check_pay",
        "description": "I think I am being underpaid, or I work excessive hours.",
    },
    {
        "href": "/guided/journey/grievance_raise",
        "title_key": "handle_complaint",
        "description": "I am experiencing harassment or unfair treatment, or I want to raise a grievance. Sensitive cases are visible throughout the open workspace.",
    },
    {
        "href": "/guided/journey/ccma_prep",
        "title_key": "ccma_notice",
        "description": "I have been dismissed or received a CCMA notice and need help preparing.",
    },
    {
        "href": "/guided/journey/review_case",
        "title_key": "review_case",
        "description": "I received a disciplinary warning and want it checked fairly, step by step.",
    },
    {
        "href": "/app/documents",
        "title_key": "create_document",
        "description": "Create document drafts you can read and fix before anything is signed.",
    },
    {
        "href": "/guided/journey/todays_actions",
        "title_key": "todays_actions",
        "description": "Today's actions: see what needs attention first.",
    },
]

# Wizard starter stubs. Each intro says honestly that the full check behind
# the card is not built into this starter page yet.
WIZARDS: dict[str, dict[str, str]] = {
    "solve": {
        "title_key": "solve_problem",
        "intro": (
            "Start by describing the problem in short words. You can also "
            "write a fuller incident note. Anything you write here is a "
            "note, not proof."
        ),
        "question": "What is the problem, in short?",
    },
    "contract": {
        "title_key": "check_contract",
        "intro": (
            "This starting page helps you note which contract or policy "
            "you want checked. The full contract check is not built into "
            "this starter page yet."
        ),
        "question": "Which contract or policy do you want to check?",
    },
    "complaint": {
        "title_key": "handle_complaint",
        "intro": (
            "Note the complaint in your own words first. This starter page "
            "does not decide anything about a complaint, and your words "
            "are a note, not proof."
        ),
        "question": "What is the complaint about, in short?",
    },
    "ccma-notice": {
        "title_key": "ccma_notice",
        "intro": (
            "Note what the letter says and any date written on it. This "
            "starter page does not work out deadlines; the CCMA workspace "
            "handles dates and forms."
        ),
        "question": "What does the notice say it is about, in short?",
    },
    "review-case": {
        "title_key": "review_case",
        "intro": (
            "This starting page helps you note which case you want to "
            "review and what you want to check first."
        ),
        "question": "Which case do you want to review?",
    },
    "create-document": {
        "title_key": "create_document",
        "intro": (
            "This starting page helps you note what document you need. "
            "Drafts created elsewhere are labelled DRAFT and still need "
            "review before use."
        ),
        "question": "What document do you need to create?",
    },
    "todays-actions": {
        "title_key": "todays_actions",
        "intro": (
            "This starting page helps you note what needs attention today. "
            "It does not rank people or cases."
        ),
        "question": "What needs attention today, in short?",
    },
}

CATEGORY_LABELS: dict[str, str] = {
    "unsure": "I'm not sure — I don't know",
    "full-time-employee": "Full-time employee",
    "part-time-employee": "Part-time employee",
    "temporary-or-casual": "Temporary, seasonal or casual work",
    "domestic-worker": "Domestic worker",
    "farm-worker": "Farm worker",
    "other": "Other",
}

BASIS_LABELS: dict[str, str] = {
    "unsure": "I'm not sure — I don't know",
    "per-hour": "per hour",
    "per-day": "per day",
    "per-week": "per week",
    "per-month": "per month",
}


def _render(template: str, **context: Any) -> HTMLResponse:
    """Render a guided template with shared, authored UI strings."""
    from app.ui.theme import get_theme, get_theme_next

    next_path = get_theme_next()
    base: dict[str, Any] = {
        # Authored strings from strings.py only; never user input.
        "banner": Markup(t("prototype_banner")),
        "english_fallback": Markup(t("english_fallback")),
        "app_title": Markup(t("app_title")),
        "unknown_label": Markup(t("unknown")),
        "theme": get_theme(),
        "theme_next": next_path if next_path.startswith("/guided") else "/guided",
    }
    base.update(context)
    html = _env.get_template(template).render(**base)
    return HTMLResponse(html)


async def _read_form(request: Request) -> dict[str, str]:
    """Parse an urlencoded request body (first value wins per name).

    The guided forms deliberately use the browser default encoding, so
    this stdlib parse is enough and needs no extra package.
    """
    body = (await request.body()).decode("utf-8", errors="replace")
    form: dict[str, str] = {}
    for name, value in parse_qsl(body, keep_blank_values=True):
        form.setdefault(name, value)
    return form


def _field(form: Mapping[str, str], name: str) -> str:
    """First value for ``name`` from a urlencoded form, stripped ('' if absent)."""
    return str(form.get(name, "")).strip()


def _ticked(form: Mapping[str, str], name: str) -> bool:
    value = form.get(name)
    return value is not None and str(value).strip().lower() not in ("", "no", "false", "0")


def _given_or_unknown(value: str, unknown_ticked: bool, empty_text: str = NOT_GIVEN) -> str:
    """Display helper: missing stays missing, never becomes zero or 'no'."""
    if value and unknown_ticked:
        return f"{value} (I don't know was also ticked)"
    return value or empty_text


def _cards_context(perspective: str = "") -> list[dict[str, Any]]:
    suffix = f"?perspective={perspective}" if perspective in ("employer", "practitioner", "helper") else ""
    return [
        {
            "href": card["href"] + suffix,
            "title": Markup(t(card["title_key"])),
            "description": Markup(card["description"]),
        }
        for card in CARDS
    ]


@router.get("", response_class=HTMLResponse)
@router.get("/", response_class=HTMLResponse)
def guided_home(request: Request) -> HTMLResponse:
    return _render("home.html", cards=_cards_context(request.query_params.get("perspective") or ""))


@router.get("/pay", response_class=HTMLResponse)
def pay_form() -> HTMLResponse:
    return _render("pay.html", title=Markup(t("check_pay")), earnings_hint=pay.EARNINGS_HINT, scope_hint=pay.SCOPE_HINT,
                   wage_fields=WAGE_FIELDS)


@router.post("/pay", response_class=HTMLResponse)
async def pay_submit(request: Request) -> HTMLResponse:
    from app.ui.workspace import _form
    try:
        form = await _form(request, unique=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    category = _field(form, "worker_category")
    basis = _field(form, "pay_basis")
    amount = _field(form, "pay_amount")
    hours = _field(form, "ordinary_hours_per_week")
    days = _field(form, "days_per_week")
    date_value = _field(form, "assessment_date")
    narrative = _field(form, "narrative")

    amount_unknown = _ticked(form, "pay_amount_unknown")
    hours_unknown = _ticked(form, "ordinary_hours_per_week_unknown")
    days_unknown = _ticked(form, "days_per_week_unknown")
    date_unknown = _ticked(form, "assessment_date_unknown")

    category_label = CATEGORY_LABELS.get(category, category)
    basis_label = BASIS_LABELS.get(basis, basis)

    missing: list[str] = []
    if category in ("", "unsure", "other"):
        missing.append("worker category")
    if not amount or amount_unknown:
        missing.append("pay amount")
    if basis in ("", "unsure"):
        missing.append("pay basis")
    hours_note = " (working-time check only)" if category == "learnership" else ""
    if not hours or hours_unknown:
        missing.append("ordinary hours per week" + hours_note)
    if not days or days_unknown:
        missing.append("days per week" + hours_note)
    if not date_value or date_unknown:
        missing.append("assessment date")

    # Phase 2 integration: run the verified deterministic pay engines.
    # Inputs ticked "I don't know" are passed as missing (None), never zero.

    _cat_map = {"learnership": "learnership", "domestic-worker": "domestic", "farm-worker": "farm",
                "full-time-employee": "standard", "part-time-employee": "standard"}
    _basis_map = {"per-hour": "hourly", "per-week": "weekly", "per-month": "monthly"}
    _facts = {
        "pay_amount": None if amount_unknown else (amount or None),
        "pay_basis": _basis_map.get(basis),
        "worker_category": _cat_map.get(category),
        "assessment_date": None if date_unknown else (date_value or None),
        "ordinary_hours_per_week": None if hours_unknown else (hours or None),
        "days_per_week": None if days_unknown else (days or None),
        **{key: _field(form, key) for key, *_ in WAGE_FIELDS},
        **{key: _field(form, key) for key in ("annual_earnings", "earnings_basis", "hours_scope", "ordinary_hours_per_day")},
    }
    check_rows = []
    if basis == "per-day" and category != "learnership":
        check_rows.append(("Pay check — daily basis",
                           "A per-day amount cannot be compared to the hourly minimum without your "
                           "ordinary hours per day. Shown as unknown rather than guessed."))
    checks = list(zip(("Working-hours check", "Earnings threshold"), working_time_findings(_facts)))
    if category == "learnership" and basis == "per-day":
        _facts["pay_basis"] = "daily"
    if basis != "per-day" or category == "learnership":
        checks.insert(0, ("Minimum wage check", wage_finding(_facts)))
    for _label, _f in checks:
        _src = "; ".join(f"{r.get('source_id', '')} {r.get('section', '')}" for r in (_f.get("source_refs") or [])) or "no verified source applied"
        check_rows.append((_label, f"[{_f.get('status')}] {_f.get('explanation_plain')} Source: {_src}"))
    if missing:
        status_text = Markup(
            "Status: Incomplete — unknown is a valid answer. Missing "
            "information is shown as missing, never as zero, and a case "
            "with missing information cannot be cleared. The checks below "
            "show exactly what could and could not be determined from what "
            "you entered. If a claim or deadline may be involved, please "
            "seek professional advice promptly."
        )
    elif basis == "per-day":
        status_text = "Status: Daily pay could not be checked with the information provided."
    else:
        status_text = Markup(
            "Status: The deterministic checker has run on the facts you entered. "
            "Read the results below for sources and any information still missing. "
            "This screen does not decide anyone's "
            "rights — for a disputed case, get professional advice."
        )

    amount_display_raw = f"R {amount} ({basis_label})" if amount else ""
    rows = [
        ("Worker category", f"{category_label} ({category})" if category else NOT_GIVEN),
        ("Pay amount (ZAR)", _given_or_unknown(amount_display_raw, amount_unknown)),
        ("Ordinary hours per week", _given_or_unknown(hours, hours_unknown)),
        ("Days per week", _given_or_unknown(days, days_unknown)),
        ("Assessment date", _given_or_unknown(date_value, date_unknown)),
        (
            "Anything else you noted (a note, not proof)",
            narrative or NOT_WRITTEN,
        ),
    ]
    return _render(
        "pay_result.html",
        title=Markup(t("check_pay")),
        rows=rows + check_rows,
        missing=missing,
        status_text=status_text,
    )


@router.get("/incident", response_class=HTMLResponse)
def incident_form() -> HTMLResponse:
    return _render("incident.html", title="Incident note")


@router.post("/incident", response_class=HTMLResponse)
async def incident_submit(request: Request) -> HTMLResponse:
    form = await _read_form(request)
    narrative = _field(form, "narrative")
    rows = [
        (
            "What happened, in your own words (a note, not proof)",
            narrative or NOT_WRITTEN,
        ),
        (
            "Date",
            _given_or_unknown(
                _field(form, "incident_date"),
                _ticked(form, "incident_date_unknown"),
            ),
        ),
        (
            "Time",
            _given_or_unknown(
                _field(form, "incident_time"),
                _ticked(form, "incident_time_unknown"),
            ),
        ),
        (
            "Where it happened",
            _given_or_unknown(
                _field(form, "location"),
                _ticked(form, "location_unknown"),
            ),
        ),
        (
            "Who was there",
            _given_or_unknown(
                _field(form, "people_present"),
                _ticked(form, "people_present_unknown"),
            ),
        ),
        (
            "Order of events (chronology)",
            _given_or_unknown(
                _field(form, "sequence"),
                _ticked(form, "sequence_unknown"),
                empty_text=NOT_WRITTEN,
            ),
        ),
    ]
    return _render(
        "incident_result.html",
        title="Incident note",
        rows=rows,
        status_text=Markup(
            "Status: Note only — not checked and not proof. No finding has "
            "been made about anyone from this note."
        ),
    )


def _wizard_context(slug: str) -> dict[str, Any]:
    wizard = WIZARDS[slug]
    return {
        "slug": slug,
        "title": Markup(t(wizard["title_key"])),
        "intro": Markup(wizard["intro"]),
        "question": Markup(wizard["question"]),
    }


@router.get("/wizard/{slug}", response_class=HTMLResponse)
def wizard_start(slug: str) -> HTMLResponse:
    if slug not in WIZARDS:
        raise HTTPException(status_code=404, detail="Unknown guided starting page")
    return _render("wizard.html", title=Markup(t(WIZARDS[slug]["title_key"])), wizard=_wizard_context(slug))


@router.post("/wizard/{slug}", response_class=HTMLResponse)
async def wizard_submit(slug: str, request: Request) -> HTMLResponse:
    if slug not in WIZARDS:
        raise HTTPException(status_code=404, detail="Unknown guided starting page")
    form = await _read_form(request)
    rows = [
        (
            "What you noted",
            _given_or_unknown(
                _field(form, "note_topic"),
                _ticked(form, "note_topic_unknown"),
            ),
        ),
        (
            "Date",
            _given_or_unknown(
                _field(form, "note_date"),
                _ticked(form, "note_date_unknown"),
            ),
        ),
        (
            "Anything else, in your own words (a note, not proof)",
            _field(form, "narrative") or NOT_WRITTEN,
        ),
    ]
    return _render(
        "wizard_result.html",
        title=Markup(t(WIZARDS[slug]["title_key"])),
        wizard=_wizard_context(slug),
        rows=rows,
        status_text=Markup(
            "Status: Starting note only — no check has run yet. This "
            "starter page is not a finished check."
        ),
    )
