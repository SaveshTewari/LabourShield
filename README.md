# Labour Shield

**South African labour compliance decision-support prototype — built local-first, offline, and deterministic.**

Labour Shield helps South African employees, employers, and HR/ER practitioners work through workplace pay, hours, dismissal, contract, grievance, and CCMA preparation matters against SHA-256–verified statutory sources without requiring prior labour-law expertise. Every deterministic finding surfaces its legal locator, verification status, and missing facts — never fabricating citations or automating disciplinary outcomes.

> [!IMPORTANT]
> **Synthetic-Data Portfolio Prototype — Not Legal Advice & No Brand-Clearance Claim**
>
> This repository is an open-source, **non-commercial portfolio prototype** created for engineering demonstration using **synthetic data only** (even after unlocking the local vault). Never enter real employee or personal data. It is a single-user local application without multi-user RBAC, is **not production-ready**, **not legal advice**, and **not endorsed by the CCMA or any statutory body**. The name **"Labour Shield"** is used strictly as a non-commercial prototype title with **no trademark, commercial, or brand-clearance claim**.

---

## Highlights

- **Verified Engineering Quality:** **910/910** automated tests passing (Exit 0 at archival commit `2267fe4`), spanning pure domain rules, contract invariants, security/privacy disclosures, end-to-end flows, and mutation checks.
- **Cross-Browser Responsive Verification:** **216/216** Chromium + Firefox viewport sweeps verified with zero horizontal overflow across desktop and mobile breakpoints.
- **Offline, Zero-JS Evidence Docket UI:** Server-rendered FastAPI + Jinja2 interface with dual **Warm Parchment** (light) and **Obsidian** (dark) themes via native CSS tokens and cookie-backed `POST /theme` switching — zero external network calls, zero client-side JS frameworks.
- **South African Domain Rules (BCEA / NMW / LRA):** Pure, deterministic rule engines covering National Minimum Wage (effective 1 March 2026), BCEA working hours & statutory earnings thresholds, Code of Practice: Dismissal (Gazette 53294), BCEA s29 contract particulars, grievance escalation cues, and tentative LRA s191 / CCMA Rule 3 timelines.
- **SHA-256 Verified Statutory Source Library:** Built-in legal source registry tracking provenance, SHA-256 file integrity, page-level locators, effective-date windows, and explicit `unverified` / `tentative` / `manual_review` boundaries.
- **Built-In Safety Guardrails:** Missing inputs are never coerced to zero or treated as compliance; unknown critical facts block any cleared outcome; no automated guilt determinations, sanction recommendations, or employee risk scoring.

---

## Interface Showcase (Warm Parchment & Obsidian Themes)

All screenshots below automatically adapt to your GitHub light/dark theme via `<picture>` (`prefers-color-scheme`).

### 1. Evidence Docket Landing (`/`)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/01-landing-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/01-landing-light.png">
  <img alt="Labour Shield landing page in Warm Parchment and Obsidian themes" src="docs/screenshots/01-landing-light.png" width="100%">
</picture>

### 2. Professional Workspace Overview (`/app?demo=1`)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/02-workspace-overview-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/02-workspace-overview-light.png">
  <img alt="Professional workspace overview showing synthetic demo vault metrics" src="docs/screenshots/02-workspace-overview-light.png" width="100%">
</picture>

### 3. Case Detail & Deterministic Findings (`/app/cases/<id>?demo=1`)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/03-case-detail-findings-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/03-case-detail-findings-light.png">
  <img alt="Synthetic case dossier with chronology, evidence, and assessment controls" src="docs/screenshots/03-case-detail-findings-light.png" width="100%">
</picture>

### 4. Guided Pay & Working Hours Checker (`/guided/pay`)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/04-guided-pay-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/04-guided-pay-light.png">
  <img alt="Guided pay and working hours checker summary on synthetic inputs" src="docs/screenshots/04-guided-pay-light.png" width="100%">
</picture>

### 5. SHA-256 Verified Legal Source Library (`/app/sources?demo=1`)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/05-sources-library-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/05-sources-library-light.png">
  <img alt="Legal source library with verification badges and integrity details" src="docs/screenshots/05-sources-library-light.png" width="100%">
</picture>

---

## Quick Start

Requires **Python 3.12+** (no cloud accounts, no API keys, no `--system-site-packages` required; `cryptography` is installed directly from `requirements.txt`). The server binds strictly to `127.0.0.1`.

```bash
# 1. Create and activate a virtual environment
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 2. Launch locally on http://127.0.0.1:8765
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```

- Open `http://127.0.0.1:8765/` for the Evidence Docket entry screen.
- Open `http://127.0.0.1:8765/app?demo=1` to explore the isolated synthetic demonstration vault.
- Open `http://127.0.0.1:8765/guided` for plain-language guided intake journeys.

### Running Tests

```bash
.venv/bin/python -m pytest tests -q
```

*(Chromium/ChromeDriver and Firefox are optional and only required if running Selenium browser tests.)*

---

## Architecture & Two Workspaces

- **Guided Mode (`/guided`)** — Plain-language adaptive journeys for pay, hours, disciplinary warnings, dismissal, harassment, contracts, grievances, and CCMA preparation. `"I don't know"` and `"Not applicable"` are always first-class answers; guided state travels in `POST` bodies and remains unsaved unless explicitly saved to a local vault.
- **Professional Workspace (`/app`)** — Single-user case-centred dossier with encrypted local case payloads and immutable evidence originals (plaintext SQLite metadata limits are explicitly documented), deterministic re-assessment snapshots, case challenger, persisted tasks, draft DOCX/PDF generation, indexed evidence bundles, and encrypted backup/restore verification.

---

## Documentation

| Document | Purpose |
| --- | --- |
| [Architecture](docs/ARCHITECTURE.md) | System layout, module boundaries, and offline local-first design |
| [Contracts](docs/CONTRACTS.md) | Pure deterministic rule contracts and finding status semantics |
| [Legal Register](docs/LEGAL_REGISTER.md) | Statutory coverage, Gazette locators, effective dates, and explicit gaps |
| [Security Summary](docs/SECURITY_SUMMARY.md) | Local vault encryption, audit logging, backup validation, and privacy limits |
| [Known Limitations](docs/KNOWN_LIMITATIONS.md) | Scope boundaries, unverified areas, and non-production disclosures |
| [Guided User Manual](docs/USER_MANUAL_GUIDED.md) | Plain-language walkthrough of guided journeys |
| [Professional User Manual](docs/USER_MANUAL_PROFESSIONAL.md) | Case management, evidence vault, bundles, and demo workspace guide |
| [Demo Instructions](docs/DEMO_INSTRUCTIONS.md) & [Demo Stories](docs/DEMO_STORIES.md) | Synthetic demonstration scenarios and guided walkthroughs |
| [Practitioner Checklist](docs/PRACTITIONER_CHECKLIST.md) | Review checklist for labour-law practitioners evaluating the prototype |
| [Test Report](docs/TEST_REPORT.md) & [Mutation Results](docs/MUTATION_RESULTS.md) | Verification methodology and mutation-testing notes |

---

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 Savesh Tewari.
