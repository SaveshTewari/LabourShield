"""Labour Shield — single-user synthetic-data-only local prototype (127.0.0.1 only).

Lead-owned integration point: loopback host validation, /guided no-store and
no-referrer headers, and mounting of agent-owned module routers (each guarded —
a missing module renders its absence honestly in /healthz instead of breaking
the app). No application-wide session or CSRF middleware; see
docs/SECURITY_SUMMARY.md.
"""
from __future__ import annotations

import importlib
from urllib.parse import parse_qsl, urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from app.core.security import host_ok
from app.ui.theme import (
    THEME_COOKIE,
    VALID_THEMES,
    html_theme_attr,
    reset_theme_context,
    safe_local_redirect,
    set_theme_context,
    theme_switcher_html,
)

app = FastAPI(title="Labour Shield (internal prototype)", docs_url=None, redoc_url=None)

# module path -> mount attribute. Lead fills these as agents deliver.
_ROUTERS: list[tuple[str, str]] = [
    ("app.ui.guided", "router"),
    ("app.ui.pro", "router"),
    ("app.ui.workspace", "router"),
    ("app.ui.wflow", "router"),
]

MOUNTED: dict[str, str] = {}


@app.middleware("http")
async def host_guard(request: Request, call_next):
    if not host_ok(request.headers.get("host")):
        return JSONResponse({"detail": "Host not allowed (loopback only)."}, status_code=400)
    next_path = request.url.path or "/app"
    if request.query_params.get("demo") == "1":
        next_path = f"{next_path}?demo=1"
    tokens = set_theme_context(request.cookies.get(THEME_COOKIE), next_path=next_path)
    try:
        response = await call_next(request)
    finally:
        reset_theme_context(tokens)
    if request.url.path.startswith("/guided"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _mount_routers() -> None:
    for mod_path, attr in _ROUTERS:
        if mod_path in MOUNTED:
            continue
        try:
            mod = importlib.import_module(mod_path)
            router = getattr(mod, attr)
        except Exception as exc:  # module absent/broken: record, don't crash app
            MOUNTED[mod_path] = f"unavailable: {type(exc).__name__}"
            continue
        app.include_router(router)
        MOUNTED[mod_path] = "mounted"


_mount_routers()


@app.post("/theme")
async def set_theme(request: Request):
    origin = request.headers.get("origin")
    if origin is not None:
        parsed = urlsplit(origin)
        if (
            origin.strip().lower() == "null"
            or parsed.scheme not in ("http", "https")
            or parsed.netloc != request.headers.get("host")
            or not host_ok(parsed.netloc)
        ):
            return JSONResponse({"detail": "Cross-origin theme change rejected."}, status_code=400)
    body = (await request.body()).decode("utf-8", errors="replace")
    form = dict(parse_qsl(body, keep_blank_values=True))
    theme = (form.get("theme") or "").strip().lower()
    if theme not in VALID_THEMES:
        return JSONResponse({"detail": "Invalid theme selection."}, status_code=400)
    target = safe_local_redirect(form.get("next"), fallback="/app")
    resp = RedirectResponse(url=target, status_code=303)
    resp.set_cookie(
        THEME_COOKIE,
        theme,
        max_age=31536000,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return resp


@app.get("/healthz")
def healthz():
    return {"status": "ok", "service": "labour-shield", "version": "0.1.0-dev",
            "modules": dict(MOUNTED)}


@app.get("/", response_class=HTMLResponse)
def home():
    from app.ui.theme import CSS, ICONS

    home_css = (
        ".entry-main{max-width:1080px;margin:0 auto;padding:1.6rem 1.4rem 2rem}"
        ".docket-entry{background:var(--card);border:1px solid var(--frame-bd);border-top:4px solid var(--copper-bd);border-radius:2px;padding:1.6rem 1.8rem 1.25rem;margin-bottom:1rem}"
        ".docket-entry h1{font-family:Georgia,Cambria,\"Times New Roman\",Times,serif;font-size:2rem;line-height:1.18;margin:.35rem 0 .65rem;color:var(--heading);max-width:34rem}"
        ".docket-lead{max-width:50rem;color:var(--ink);margin:0 0 1.05rem;font-size:1.02rem;line-height:1.58}"
        ".docket-meta{display:flex;flex-wrap:wrap;gap:.45rem 1.4rem;margin-top:1.15rem;padding-top:.8rem;border-top:1px solid var(--line);font-size:.8rem;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:var(--mut)}"
        ".mode-grid{margin:1.15rem 0 .5rem}"
        "@media(min-width:860px){.mode-grid{grid-template-columns:repeat(3,1fr)}}"
        ".modecard{display:flex;flex-direction:column;background:var(--card);border:1px solid var(--line);border-top:3px solid var(--teal);border-radius:2px;padding:1.15rem 1.2rem;color:var(--ink);text-decoration:none}"
        ".modecard-pro{border-top-color:var(--frame-bd)}"
        ".modecard-demo{border-top-color:var(--copper-bd)}"
        ".modecard:hover{background:var(--surface-alt);border-color:var(--input-hover)}"
        ".modecard .kicker{margin-bottom:.35rem}"
        ".modecard h2{display:flex;align-items:center;gap:.45rem;font-size:1.22rem;line-height:1.25;border-bottom:0;margin:0 0 .5rem;padding:0;color:var(--heading)}"
        ".modecard h2 svg{flex:0 0 18px;color:var(--teal)}"
        ".modecard-pro h2 svg{color:var(--heading)}"
        ".modecard-demo h2 svg{color:var(--copper)}"
        ".modecard p{margin:0 0 1rem;color:var(--ink);font-size:.94rem;line-height:1.5;flex:1}"
        ".mode-cta{font-size:.86rem;font-weight:700;color:var(--teal);border-top:1px solid var(--line);padding-top:.6rem;margin-top:auto}"
        ".modecard-pro .mode-cta{color:var(--heading)}"
        ".modecard-demo .mode-cta{color:var(--copper)}"
        ".qhelp-panel{padding:1rem 1.15rem}"
        ".qhelp-grid{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,280px),1fr));gap:.55rem}"
        ".qhelp-grid li{margin:0}"
        ".qhelp-grid a{display:flex;align-items:center;justify-content:space-between;gap:.75rem;padding:.62rem .8rem;background:var(--bg);border:1px solid var(--line);border-left:3px solid var(--line-strong);border-radius:2px;color:var(--heading);text-decoration:none;font-weight:600;font-size:.93rem}"
        ".qhelp-grid a:hover{background:var(--surface-alt);border-color:var(--input-hover);border-left-color:var(--teal);text-decoration:underline}"
        ".qhelp-arrow{color:var(--mut);font-weight:700;flex:0 0 auto}"
        ".qhelp-note{margin:.95rem 0 0;padding-top:.75rem;border-top:1px solid var(--line)}"
        "@media(max-width:640px){.entry-main{padding:1rem}.docket-entry{padding:1.2rem 1.1rem 1rem}.docket-entry h1{font-size:1.62rem}}"
        "@media print{.docket-entry,.modecard,.qhelp-panel,.qhelp-grid a{background:#fff;color:#111;border-color:#555;break-inside:avoid}.mode-cta,.qhelp-arrow{color:#111}}"
    )

    cards = "".join(
        f'<a class="card modecard {cls}" href="{href}">'
        f'<span class="kicker">{role}</span>'
        f'<h2>{ICONS[icon]} {title}</h2>'
        f'<p>{desc}</p>'
        f'<span class="mode-cta">{cta}</span></a>'
        for icon, cls, role, title, desc, href, cta in [
            ("home", "modecard-guided", "Plain-language intake", "Guided mode",
             "No labour-law knowledge needed. Answer plain questions about pay, hours, warnings, "
             "contracts, grievances or a CCMA letter — “I don’t know” is always a valid answer.",
             "/guided", "Open guided mode →"),
            ("report", "modecard-pro", "Practitioner dossier", "Professional workspace",
             "Cases, encrypted evidence, deterministic checks with source references, "
             "correct-and-recheck, drafts and indexed bundles for practitioners.",
             "/app", "Open workspace →"),
            ("challenge", "modecard-demo", "Synthetic sandbox", "Demonstration workspace",
             "Isolated synthetic South African cases showing a lateness dispute, "
             "the March 2026 wage change, a disputed CCMA date and a confidential grievance.",
             "/app?demo=1", "Open demonstration →"),
        ])
    problems = "".join(
        f'<li><a href="{h}"><span>{esc}</span><span class="qhelp-arrow" aria-hidden="true">→</span></a></li>'
        for esc, h in [
            ("I think I am being underpaid", "/guided/pay"),
            ("I work excessive hours", "/guided/pay"),
            ("I received a disciplinary warning", "/guided/incident"),
            ("I need help understanding my contract", "/app/contracts"),
            ("I am experiencing harassment or unfair treatment", "/app/grievances"),
            ("I need help preparing for the CCMA", "/app/ccma"),
            ("Handle an employee complaint", "/guided/wizard/complaint"),
            ("Review a case", "/guided/wizard/review-case"),
        ])
    return f"""<!doctype html><html lang="en"{html_theme_attr()}><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Labour Shield — South African labour relations</title><style>{CSS}{home_css}</style></head><body>
<a class="skip" href="#main">Skip to main content</a>
<header class="topbar"><span class="brand">{ICONS['shield']} Labour Shield <small>Synthetic data only</small></span>
<nav aria-label="Modes"><a href="/guided">Guided mode</a><a href="/app">Professional workspace</a><a href="/app?demo=1">Demo data</a></nav></header>
<main class="main entry-main" id="main">
<section class="docket-entry" aria-labelledby="entry-title">
<p class="eyebrow">South African labour relations · Evidence docket</p>
<h1 id="entry-title">Workplace problems, worked through properly.</h1>
<p class="docket-lead">Labour Shield helps South African employers, employees and practitioners describe a workplace problem,
check it against official legal sources (with each source's verification status shown), correct what is missing, and prepare reviewable documents —
without needing to know labour legislation first. It works entirely on your own computer.</p>
<div class="row"><a class="btn teal" href="/guided">Start in guided mode</a><a class="btn ghost" href="/app?demo=1">See the demonstration</a></div>
<div class="docket-meta" aria-label="Workspace properties"><span>Local-first &amp; offline</span><span>Zero external network</span><span>No automated decisions</span></div>
</section>
<div class="notice" role="note"><strong>Internal prototype.</strong> Synthetic data only, even after unlocking. Never enter real employee data.
Single-user demonstration only. No production use or CCMA endorsement.
Professional legal validation is outstanding. This is not legal advice.</div>
<section class="grid mode-grid" aria-label="Choose a workspace mode">{cards}</section>
<h2>Quick help with a common problem</h2>
<div class="card qhelp-panel"><ul class="qhelp-grid">{problems}</ul>
<p class="hint qhelp-note">Check each result for missing information, source references and limits. Nothing here decides guilt, dismissal or sanctions.</p></div>
<footer class="footer"><div>Local-first and offline-capable · English interface (other official languages displayed in English until reviewed translations are available) · Case payloads are encrypted locally. Metadata and document exports can be read in plaintext. <a href="/app/settings">Privacy limits</a></div>{theme_switcher_html("/")}</footer>
</main></body></html>"""
