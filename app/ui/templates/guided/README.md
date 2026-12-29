# Guided UI (Agent 15) — integration notes for the lead

Owned files: `app/ui/guided.py`, `app/ui/templates/guided/`, `tests/ui/`.
Read-only deps: `app/ui/strings.py` (labels/banner via `t()`), `app/core/findings.py`
(status vocabulary respected in copy: unknown/missing is never shown as cleared).

## Mounting (do this in `app/main.py`, lead-owned)

```python
from app.ui.guided import router as guided_router

app.include_router(guided_router)
```

That exposes:

| Route | Purpose |
|---|---|
| `GET /guided` | Home with the 8 task cards from `strings.py` (solve, contract, pay, complaint, CCMA notice, review case, create document, today's actions) |
| `GET /guided/wizard/{slug}` | Honest starter stub per card (slugs: `solve`, `contract`, `complaint`, `ccma-notice`, `review-case`, `create-document`, `todays-actions`). Unknown slug → 404 |
| `POST /guided/wizard/{slug}` | Echoes the starter note (escaped) with a "starting note only" status |
| `GET /guided/pay` | Pay form: worker category select (incl. `value="unsure"` / "I don't know"), pay amount + basis, ordinary hours/week, days/week, assessment date, optional note |
| `POST /guided/pay` | Echoes a structured summary + text status. States explicitly that pay results come from a deterministic checker and that this page has not run one yet (no finding claimed) |
| `GET /guided/incident` | Narrative textarea labelled "your words are a note, not proof" + chronology fields (date, time, location, people present, order of events) |
| `POST /guided/incident` | Echoes the note/chronology (escaped) with a "note only, not proof" status |

## Contracts / decisions the lead should know

- **No new dependencies.** `python-multipart` is not in `requirements.txt`, and the
  installed Starlette version's `Request.form()` asserts on it even for urlencoded
  bodies. Forms therefore intentionally use the native urlencoded encoding and
  `guided.py` parses the body with the standard library (`urllib.parse.parse_qsl`).
  Do not switch the templates to `enctype="multipart/form-data"` unless multipart
  is added by the lead (then handlers could move to FastAPI `Form(...)`).
- **No persistence, no rule calls.** POSTs are stateless echoes for checking.
  Wiring the pay checker (Agent 4 / `app/rules/pay.py`) or case stores is a
  lead integration step; the summary/status copy is written so a real
  deterministic-checker result can replace the "no checker has run yet" line.
- **Escaping:** Jinja2 `Environment(autoescape=True)`. User values are plain
  strings (always escaped; covered by `<script>` probes in tests). Only
  authored strings from `strings.py`/this module are wrapped in `Markup`.
- **Unknown ≠ zero/false:** blank or "I don't know"-ticked answers render as
  "Not given — I don't know" and pay summaries with gaps say
  "Incomplete … cannot be cleared", matching `docs/CONTRACTS.md`.
- **Accessibility:** `lang="en"`, viewport meta, skip link, labelled native
  controls, `:focus-visible` outline, status always as text (never colour-only),
  no scripts/external assets/fonts. WCAG 2.2 AA is the target, not a certified claim.
- **Limits:** wizard stubs are starting pages, clearly labelled as such (no
  placeholder presented as a working check). Dates echo as entered (ISO).
  English only, per `strings.py` enabled languages.

## Tests

`.venv/bin/python -m pytest tests/ui -q` — builds a throwaway FastAPI app
mounting only this router (never imports `app.main`).
