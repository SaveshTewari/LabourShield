"""Evidence Docket design system (Checkpoint 3 Slice 1).

Offline, zero-JS design tokens and shell:
- Softened Warm Parchment (default light :root, color-scheme: light)
- Obsidian Docket (@media prefers-color-scheme: dark & [data-theme="obsidian"])
- Print dossier stylesheet (@media print)
- Grouped workspace navigation preserving all 12 destinations and ?demo=1
- Optional zero-JS server-side theme preference ContextVar & switcher form
"""
from __future__ import annotations

from contextvars import ContextVar, Token
import html
from urllib.parse import urlsplit

THEME_COOKIE = "ls_theme"
VALID_THEMES = ("system", "parchment", "obsidian")

_current_theme: ContextVar[str] = ContextVar("ls_theme", default="system")
_current_next: ContextVar[str] = ContextVar("ls_theme_next", default="/app")

_OBSIDIAN_TOKENS = """--navy:#243842;--navy2:#2e4854;--navy-act:#1b2b33;
--chrome-bg:#090c0e;--chrome-bg2:#11181d;--chrome-ink:#ebe7df;
--nav-ink:#dfe5e8;--nav-mut:#a8b5bc;--nav-hover:#21323b;--sidebar-rule:#566f7c;
--teal:#58b8b3;--teal-h:#70cac5;--teal-act:#429e99;--teal-bg:#122929;--teal-l:#122929;
--teal-btn:#165958;--teal-btn-h:#1c6c6a;--teal-btn-act:#104241;--teal-btn-bd:#48a6a1;
--ghost-bg:#151c21;--ghost-ink:#e6e2da;--ghost-bd:#7f919c;--ghost-h:#222d35;--ghost-act:#2b3842;
--bg:#0c1013;--card:#151c21;--surface-alt:#1d262d;--row-hover:#1b242a;--tl-warn-bg:#211c12;--field-bg:#10161a;
--ink:#e6e2da;--heading:#f0ece3;--mut:#a3aeb5;
--line:#2b363e;--line-strong:#5c6f7c;--frame-bd:#5c6f7c;--rule-strong:#5c6f7c;--total-rule:#58b8b3;
--input-border:#6f808c;--input-hover:#58b8b3;
--btn-ink:#f0ece3;--btn-bd:#5d7b89;
--copper:#e09f5e;--copper-bg:#291e14;--copper-bd:#b8793d;
--ok:#7cc59b;--ok-bg:#14251c;--ok-bd:#51936d;
--warn:#e5b864;--warn-bg:#282012;--warn-bd:#b48636;
--bad:#eb8581;--bad-bg:#2b1616;--bad-bd:#b9534f;
--disabled-bg:#192025;--disabled-ink:#8f9ba3;
--focus-ring:#6ecac5;--focus-halo:#0c1013;--nav-active-bar:#70cac5;--accent-ctl:#58b8b3;
color-scheme:dark"""

_PARCHMENT_TOKENS = """--navy:#16242a;--navy2:#1f333b;--navy-act:#0e181c;
--chrome-bg:#16242a;--chrome-bg2:#1f333b;--chrome-ink:#f3f0e9;
--nav-ink:#e4e9eb;--nav-mut:#bcc9ce;--nav-hover:#284049;--sidebar-rule:#667f89;
--teal:#175c5b;--teal-h:#114746;--teal-act:#0b3332;--teal-bg:#dce9e7;--teal-l:#dce9e7;
--teal-btn:#175c5b;--teal-btn-h:#114746;--teal-btn-act:#0b3332;--teal-btn-bd:#175c5b;
--ghost-bg:#f6f3ec;--ghost-ink:#16242a;--ghost-bd:#16242a;--ghost-h:#dfd9cc;--ghost-act:#d1cab9;
--bg:#e6e1d6;--card:#f6f3ec;--surface-alt:#dbd5c8;--row-hover:#eee9de;--tl-warn-bg:#f1e8d6;--field-bg:#f6f3ec;
--ink:#1e2326;--heading:#16242a;--mut:#4d5357;
--line:#c4bdb0;--line-strong:#888072;--frame-bd:#16242a;--rule-strong:#16242a;--total-rule:#16242a;
--input-border:#635d54;--input-hover:#16242a;
--btn-ink:#f6f3ec;--btn-bd:#16242a;
--copper:#7a4515;--copper-bg:#f1e4d4;--copper-bd:#8f531d;
--ok:#28523c;--ok-bg:#e0ebe4;--ok-bd:#3d6851;
--warn:#6f4306;--warn-bg:#f2e6cb;--warn-bd:#87540b;
--bad:#832724;--bad-bg:#f3e1e0;--bad-bd:#9b3532;
--disabled-bg:#ddd8cc;--disabled-ink:#4f5559;
--focus-ring:#16242a;--focus-halo:#f6f3ec;--nav-active-bar:#f6f3ec;--accent-ctl:#16242a;
color-scheme:light"""

CSS = f"""
:root{{{_PARCHMENT_TOKENS}}}
@media (prefers-color-scheme: dark){{
  :root:not([data-theme="parchment"]){{{_OBSIDIAN_TOKENS}}}
  :root:not([data-theme="parchment"]) a:focus-visible,
  :root:not([data-theme="parchment"]) button:focus-visible,
  :root:not([data-theme="parchment"]) input:focus-visible,
  :root:not([data-theme="parchment"]) select:focus-visible,
  :root:not([data-theme="parchment"]) textarea:focus-visible,
  :root:not([data-theme="parchment"]) summary:focus-visible,
  :root:not([data-theme="parchment"]) [tabindex]:focus-visible,
  :root:not([data-theme="parchment"]) .topbar :focus-visible,
  :root:not([data-theme="parchment"]) .sidebar :focus-visible,
  :root:not([data-theme="parchment"]) .hero :focus-visible,
  :root:not([data-theme="parchment"]) .mnav-list :focus-visible{{outline:3px solid var(--focus-ring);outline-offset:2px;box-shadow:0 0 0 2px var(--focus-halo)}}
  :root:not([data-theme="parchment"]) .sidebar:focus-visible{{outline:3px solid var(--focus-ring);outline-offset:-3px;box-shadow:none}}
  :root:not([data-theme="parchment"]) .mnav-btn:focus-visible{{outline:3px solid var(--focus-ring);outline-offset:-4px;box-shadow:none}}
  :root:not([data-theme="parchment"]) .skip:focus,
  :root:not([data-theme="parchment"]) .skip:focus-visible{{background:var(--card);color:var(--heading);outline:3px solid var(--focus-ring);box-shadow:0 0 0 2px var(--focus-halo)}}
  :root:not([data-theme="parchment"]) input[type="checkbox"],
  :root:not([data-theme="parchment"]) input[type="radio"]{{accent-color:var(--accent-ctl)}}
}}
[data-theme="obsidian"]{{{_OBSIDIAN_TOKENS}}}
[data-theme="obsidian"] a:focus-visible,
[data-theme="obsidian"] button:focus-visible,
[data-theme="obsidian"] input:focus-visible,
[data-theme="obsidian"] select:focus-visible,
[data-theme="obsidian"] textarea:focus-visible,
[data-theme="obsidian"] summary:focus-visible,
[data-theme="obsidian"] [tabindex]:focus-visible,
[data-theme="obsidian"] .topbar :focus-visible,
[data-theme="obsidian"] .sidebar :focus-visible,
[data-theme="obsidian"] .hero :focus-visible,
[data-theme="obsidian"] .mnav-list :focus-visible{{outline:3px solid var(--focus-ring);outline-offset:2px;box-shadow:0 0 0 2px var(--focus-halo)}}
[data-theme="obsidian"] .sidebar:focus-visible{{outline:3px solid var(--focus-ring);outline-offset:-3px;box-shadow:none}}
[data-theme="obsidian"] .mnav-btn:focus-visible{{outline:3px solid var(--focus-ring);outline-offset:-4px;box-shadow:none}}
[data-theme="obsidian"] .skip:focus,
[data-theme="obsidian"] .skip:focus-visible{{background:var(--card);color:var(--heading);outline:3px solid var(--focus-ring);box-shadow:0 0 0 2px var(--focus-halo)}}
[data-theme="obsidian"] input[type="checkbox"],
[data-theme="obsidian"] input[type="radio"]{{accent-color:var(--accent-ctl)}}
[data-theme="parchment"]{{{_PARCHMENT_TOKENS}}}
*{{box-sizing:border-box}}html{{scrollbar-gutter:stable;scroll-padding-top:150px}}
body{{margin:0;font-family:system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;background:var(--bg);color:var(--ink);line-height:1.52;font-size:15.5px;-webkit-font-smoothing:antialiased}}
.serif{{font-family:Georgia,Cambria,"Times New Roman",Times,serif;letter-spacing:-0.01em}}
.mono,code,pre{{font-family:ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,"Liberation Mono",monospace}}
code{{font-size:0.88em}}
.num{{font-variant-numeric:tabular-nums}}
.eyebrow{{font-size:0.74rem;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;color:var(--copper)}}
.kicker{{font-size:0.76rem;font-weight:700;letter-spacing:0.06em;text-transform:uppercase;color:var(--mut)}}
.case-id{{display:inline-block;font-family:ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,"Liberation Mono",monospace;font-size:0.8rem;font-weight:700;letter-spacing:0.03em;color:var(--copper);background:var(--copper-bg);border:1px solid var(--copper-bd);border-radius:2px;padding:0.12rem 0.45rem;margin-bottom:0.35rem}}
a{{color:var(--teal);text-decoration-thickness:1px;text-underline-offset:2px}}
a:hover{{color:var(--teal-h)}}
a:focus-visible,button:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible,summary:focus-visible,[tabindex]:focus-visible{{outline:3px solid var(--navy);outline-offset:2px;box-shadow:0 0 0 2px #fff}}
.topbar :focus-visible,.sidebar :focus-visible,.hero :focus-visible{{outline:3px solid #fff;outline-offset:2px;box-shadow:0 0 0 2px var(--navy)}}
.sidebar:focus-visible{{outline:3px solid #fff;outline-offset:-3px;box-shadow:none}}
.skip{{position:absolute;left:-9999px;color:var(--navy);font-weight:700}}.skip:focus,.skip:focus-visible{{left:8px;top:8px;background:var(--card);padding:8px 10px;border-radius:2px;z-index:99;outline:3px solid #fff;outline-offset:2px;box-shadow:0 0 0 2px var(--navy)}}
.topbar{{background:var(--chrome-bg);color:var(--chrome-ink);padding:.65rem 1.2rem;display:flex;gap:1rem;align-items:center;position:sticky;top:0;z-index:20;border-bottom:1px solid var(--line)}}
.brand{{color:var(--chrome-ink);text-decoration:none;font-weight:700;font-size:1.05rem;display:flex;gap:.5rem;align-items:center}}
.brand:hover{{color:var(--nav-ink)}}
.brand small{{font-weight:400;font-size:0.78rem;color:var(--nav-mut);border-left:1px solid var(--sidebar-rule);padding-left:.55rem}}
.topbar nav{{margin-left:auto;display:flex;gap:1rem;align-items:center}}.topbar nav a{{color:var(--nav-ink);text-decoration:none;font-size:0.9rem;font-weight:600}}.topbar nav a:hover{{color:var(--chrome-ink);text-decoration:underline}}
.layout{{display:flex;min-height:calc(100vh - 52px)}}
.sidebar{{width:254px;flex:0 0 254px;background:var(--chrome-bg2);color:var(--nav-ink);padding:.6rem .6rem;position:sticky;top:52px;height:calc(100vh - 52px);overflow-y:auto;align-self:flex-start;border-right:1px solid var(--line)}}
.nav-group{{margin-bottom:.55rem}}
.nav-group:last-child{{margin-bottom:0}}
.nav-group-label{{font-size:0.68rem;font-weight:700;letter-spacing:0.09em;text-transform:uppercase;color:var(--nav-mut);padding:.15rem .55rem .2rem;border-bottom:1px solid var(--sidebar-rule);margin:0 .1rem .2rem}}
.formgrid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,250px),1fr));gap:.2rem 1.4rem}}
label.check{{display:flex;gap:.55rem;align-items:flex-start;font-weight:600;margin:.55rem 0}}
label.check input{{width:1.15rem;height:1.15rem;flex:0 0 auto;margin-top:.2rem}}
.bar-row{{display:grid;grid-template-columns:130px 1fr 2.2rem;gap:.5rem;align-items:center;margin:.35rem 0;font-variant-numeric:tabular-nums}}
.bar-track{{background:var(--teal-bg);border:1px solid var(--line);border-radius:2px;height:14px;overflow:hidden}}
.bar{{height:14px;background:var(--teal);border-radius:1px}}
fieldset{{border:1.5px solid var(--line-strong);border-radius:2px;margin:1rem 0;background:var(--card)}}legend{{font-weight:700;color:var(--heading);padding:0 .4rem}}
.radio-row{{display:flex;gap:1rem;flex-wrap:wrap}}.radio-row label{{display:flex;gap:.35rem;align-items:center;font-weight:600}}.radio-row input{{width:1.15rem;height:1.15rem}}
.sidebar a{{display:flex;gap:.55rem;align-items:center;color:var(--nav-ink);text-decoration:none;padding:.32rem .6rem;border-radius:2px;margin:.06rem 0;font-size:0.88rem}}
.sidebar a:hover{{background:var(--nav-hover);color:var(--chrome-ink)}}.sidebar a[aria-current="page"]{{background:var(--teal-btn);color:var(--btn-ink);font-weight:700;box-shadow:inset 3px 0 0 var(--nav-active-bar)}}
.sidebar svg{{flex:0 0 18px;opacity:.92}}
.main{{flex:1;padding:1.4rem;max-width:1160px;min-width:0;overflow-wrap:anywhere}}
h1,h2,h3{{color:var(--heading)}}
h1{{font-family:Georgia,Cambria,"Times New Roman",Times,serif;margin:.2rem 0 .6rem;font-size:1.85rem;line-height:1.2;letter-spacing:-0.01em}}
h2{{font-family:Georgia,Cambria,"Times New Roman",Times,serif;margin:1.4rem 0 .5rem;font-size:1.3rem;line-height:1.28;border-bottom:1px solid var(--line);padding-bottom:.25rem}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:2px;padding:1.1rem 1.2rem}}
.card-tint{{background:var(--surface-alt);border:1px solid var(--line);border-radius:2px;padding:.9rem 1rem}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,240px),1fr));gap:1rem}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,180px),1fr));gap:1rem;margin:1rem 0}}
@media(min-width:1000px){{.kpis{{grid-template-columns:repeat(3,1fr)}}}}
button,a,input,select,textarea,h1,h2,h3{{scroll-margin-top:150px}}
.tabs{{display:flex;gap:.4rem;flex-wrap:wrap;position:sticky;top:52px;background:var(--bg);padding:.5rem 0;z-index:5;border-bottom:2px solid var(--rule-strong)}}
.tabs a{{background:var(--card);color:var(--heading);border:1px solid var(--line-strong);border-radius:2px;padding:.3rem .8rem;text-decoration:none;font-weight:700;font-size:.88rem}}
.tabs a:hover{{background:var(--ghost-h);border-color:var(--input-hover);color:var(--heading)}}
.case-head{{background:var(--bg);padding:.4rem 0}}
.kpi{{background:var(--card);border:1px solid var(--line);border-top:3px solid var(--teal);border-radius:2px;padding:.9rem}}
.kpi .n{{font-size:1.7rem;font-weight:800;color:var(--heading);font-variant-numeric:tabular-nums}}.kpi .l{{color:var(--mut);font-size:.88rem;font-weight:600}}.kpi .s{{font-size:.82rem;color:var(--mut)}}
.btn{{display:inline-flex;align-items:center;justify-content:center;gap:.4rem;background:var(--navy);color:var(--btn-ink);border:1.5px solid var(--btn-bd);border-radius:2px;padding:.58rem 1.05rem;font-size:.96rem;font-weight:700;cursor:pointer;text-decoration:none}}
.btn:hover:not(:disabled){{background:var(--navy2);border-color:var(--input-hover);color:var(--btn-ink)}}.btn:active:not(:disabled){{background:var(--navy-act);border-color:var(--btn-bd);color:var(--btn-ink)}}
.btn.teal{{background:var(--teal-btn);border-color:var(--teal-btn-bd);color:var(--btn-ink)}}.btn.teal:hover:not(:disabled){{background:var(--teal-btn-h);border-color:var(--teal-h);color:var(--btn-ink)}}.btn.teal:active:not(:disabled){{background:var(--teal-btn-act);border-color:var(--teal);color:var(--btn-ink)}}
.btn.ghost{{background:var(--ghost-bg);color:var(--ghost-ink);border:1.5px solid var(--ghost-bd)}}.btn.ghost:hover:not(:disabled){{background:var(--ghost-h);border-color:var(--input-hover);color:var(--ghost-ink)}}.btn.ghost:active:not(:disabled){{background:var(--ghost-act);color:var(--ghost-ink)}}
.btn:disabled{{background:var(--disabled-bg);color:var(--disabled-ink);border-color:var(--line-strong);cursor:not-allowed}}button.btn{{font:inherit;font-weight:700}}
table{{border-collapse:collapse;width:100%;background:var(--card);font-size:.92rem}}
th,td{{border:1px solid var(--line);padding:.5rem .65rem;text-align:left;vertical-align:top}}
th{{background:var(--surface-alt);color:var(--heading);font-size:.78rem;font-weight:700;text-transform:uppercase;letter-spacing:.04em;border-top:2px solid var(--rule-strong);border-bottom:1px solid var(--line-strong)}}
th.r,td.r{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}}
tbody tr:hover{{background:var(--row-hover)}}
.badge{{display:inline-flex;align-items:center;gap:.3rem;padding:.14rem .5rem;border-radius:2px;font-size:.75rem;font-weight:700;letter-spacing:.04em;text-transform:uppercase;border:1px solid currentColor;line-height:1.35}}
.st-ok{{color:var(--ok);background:var(--ok-bg);border-color:var(--ok-bd)}}
.st-warn{{color:var(--warn);background:var(--warn-bg);border-color:var(--warn-bd)}}
.st-bad{{color:var(--bad);background:var(--bad-bg);border-color:var(--bad-bd)}}
.st-mut{{color:var(--mut);background:var(--surface-alt);border-color:var(--input-border)}}
.st-copper{{color:var(--copper);background:var(--copper-bg);border-color:var(--copper-bd)}}
.st-teal{{color:var(--teal);background:var(--teal-bg);border-color:var(--teal)}}
.notice{{border:1px solid var(--warn-bd);border-left:4px solid var(--warn-bd);background:var(--warn-bg);color:var(--ink);border-radius:2px;padding:.7rem 1rem;margin:1rem 0}}
.err{{border:1px solid var(--bad-bd);border-left:4px solid var(--bad-bd);background:var(--bad-bg);color:var(--ink);border-radius:2px;padding:.7rem 1rem}}
.okbox{{border:1px solid var(--ok-bd);border-left:4px solid var(--ok-bd);background:var(--ok-bg);color:var(--ink);border-radius:2px;padding:.7rem 1rem}}
label{{display:block;font-weight:700;color:var(--heading);margin:.8rem 0 .25rem}}
input,select,textarea{{width:100%;padding:.52rem .65rem;border:1.5px solid var(--input-border);border-radius:2px;font:inherit;background:var(--field-bg);color:var(--ink)}}
input:hover:not(:disabled),select:hover:not(:disabled),textarea:hover:not(:disabled){{border-color:var(--input-hover)}}
input:focus,select:focus,textarea:focus{{border-color:var(--input-hover)}}
input:user-invalid,select:user-invalid,textarea:user-invalid,[aria-invalid="true"]{{border-color:var(--bad)}}
input:disabled,select:disabled,textarea:disabled{{background:var(--disabled-bg);border-color:var(--line-strong);color:var(--disabled-ink);cursor:not-allowed;opacity:1}}
input[type="checkbox"],input[type="radio"]{{width:1.15rem;height:1.15rem;padding:0;accent-color:var(--navy);border-color:var(--input-border);cursor:pointer}}
textarea{{min-height:6rem;resize:vertical}}.hint{{font-weight:400;color:var(--mut);font-size:.88rem}}
.row{{display:flex;gap:.8rem;flex-wrap:wrap;align-items:center;margin:.8rem 0}}
.hero{{background:var(--chrome-bg2);color:var(--chrome-ink);border:1px solid var(--frame-bd);border-top:4px solid var(--copper-bd);border-radius:2px;padding:1.85rem 2rem;margin-bottom:1.2rem}}
.hero h1{{color:var(--chrome-ink);margin-top:0}}.hero p{{max-width:48rem;color:var(--nav-ink)}}
.hero a{{color:var(--nav-ink)}}
.modecard{{text-decoration:none;color:var(--ink);display:block;border-top:3px solid var(--teal)}}.modecard h2{{border-bottom:0;margin-top:.2rem;padding-bottom:0}}.modecard:hover{{border-color:var(--teal)}}
details{{background:var(--card);border:1px solid var(--line);border-radius:2px;padding:.7rem 1rem;margin:.6rem 0}}summary{{cursor:pointer;font-weight:700;color:var(--heading)}}
.mnav{{display:none}}.mnav-btn::-webkit-details-marker{{display:none}}
.footer{{color:var(--mut);font-size:.86rem;border-top:2px solid var(--rule-strong);margin-top:2rem;padding-top:1rem;display:flex;flex-direction:column;gap:.75rem}}
.theme-switcher{{display:flex;flex-wrap:wrap;align-items:center;gap:.45rem .6rem;margin:0;padding:0}}
.theme-switcher-lbl{{font-size:.72rem;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--mut);margin-right:.15rem}}
.theme-switcher .theme-btn{{width:auto;min-height:0;display:inline-flex;align-items:center;justify-content:center;padding:.24rem .62rem;font-size:.78rem;font-weight:700;border:1.5px solid var(--input-border);border-radius:2px;background:var(--surface-alt);color:var(--ink);cursor:pointer;font-family:inherit}}
.theme-switcher .theme-btn:hover{{background:var(--ghost-h);border-color:var(--input-hover);color:var(--heading)}}
.theme-switcher .theme-btn[aria-pressed="true"]{{background:var(--navy);color:var(--btn-ink);border-color:var(--navy)}}
.docket-head{{background:var(--card);border:1px solid var(--line);border-top:3px solid var(--frame-bd);border-radius:2px;padding:1.05rem 1.25rem;margin:0 0 1.1rem}}
.docket-head h1{{margin:.18rem 0 .45rem}}
.docket-head p:last-child{{margin-bottom:0}}
.docket-meta{{display:flex;flex-wrap:wrap;align-items:center;gap:.45rem .65rem;margin:.35rem 0 0;font-size:.88rem;color:var(--mut)}}
.demo-banner{{border:1px solid var(--warn-bd);border-left:4px solid var(--warn-bd);background:var(--warn-bg);color:var(--ink);border-radius:2px;padding:.6rem .95rem;margin:.7rem 0 1rem;display:flex;flex-wrap:wrap;align-items:center;gap:.4rem .6rem;font-size:.92rem}}
.sensitive-strip{{border:1px solid var(--bad-bd);border-left:4px solid var(--bad-bd);background:var(--bad-bg);color:var(--ink);border-radius:2px;padding:.55rem .9rem;margin:.6rem 0;display:flex;flex-wrap:wrap;align-items:center;gap:.4rem .6rem;font-size:.9rem}}
.kpi-strip{{background:var(--surface-alt);border:1px solid var(--line);border-left:3px solid var(--frame-bd);border-radius:2px;padding:.75rem 1rem;margin:.8rem 0 1.1rem;display:flex;flex-direction:column;gap:.45rem;font-size:.92rem;font-variant-numeric:tabular-nums}}
.kpi-strip p{{margin:0}}
.action-list{{list-style:none;margin:0;padding:0}}
.action-item{{border-bottom:1px solid var(--line);padding:.55rem 0;display:flex;flex-direction:column;gap:.2rem}}
.action-item:last-child{{border-bottom:0;padding-bottom:0}}
.action-item:first-child{{padding-top:0}}
.action-bar{{display:flex;flex-wrap:wrap;gap:.6rem;align-items:center;margin:.7rem 0}}
.filter-bar{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,180px),1fr));gap:.6rem .9rem;align-items:end}}
.filter-bar label{{margin:.1rem 0 .2rem}}
.table-wrap{{overflow-x:auto;border-radius:2px;margin:.5rem 0}}
.num-cell{{font-variant-numeric:tabular-nums;white-space:nowrap}}
.field-full{{grid-column:1 / -1}}
.findings-list{{display:flex;flex-direction:column;gap:.75rem;margin:.7rem 0}}
.findings-table{{display:block;border:0;background:transparent;width:100%;border-collapse:separate;font-size:inherit}}
.findings-table > tbody{{display:flex;flex-direction:column;gap:.75rem;margin:.7rem 0}}
.findings-table tr.finding-card{{display:block;width:100%;min-width:0}}
.findings-table tr.finding-card:hover{{background:var(--card)}}
.findings-table tr.finding-card > td{{display:block;border:0;padding:0;min-width:0;max-width:100%;overflow-wrap:anywhere}}
.findings-table tr.finding-card > td.finding-head{{display:grid;grid-template-columns:minmax(0,1fr) auto;grid-template-areas:"title badge" "title code";align-items:start;gap:.2rem .8rem;margin-bottom:.45rem;padding-bottom:.45rem;border-bottom:1px solid var(--line)}}
.findings-table td.finding-head > .finding-title{{grid-area:title;min-width:0}}
.findings-table td.finding-head > .badge{{grid-area:badge;justify-self:end;max-width:100%;overflow-wrap:anywhere}}
.findings-table td.finding-head > br{{display:none}}
.findings-table td.finding-head > code.hint{{grid-area:code;justify-self:end;max-width:100%;overflow-wrap:anywhere;font-size:.78rem}}
.findings-table tr.finding-card > td:last-child{{margin:.35rem 0 0;line-height:1.52}}
.findings-table tr.finding-card > td:last-child .finding-rem{{margin:.35rem 0}}
.findings-table code{{overflow-wrap:anywhere}}
.finding-card{{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--line-strong);border-radius:2px;padding:.9rem 1.05rem}}
.finding-ok{{border-left-color:var(--ok-bd)}}
.finding-warn{{border-left-color:var(--warn-bd)}}
.finding-bad{{border-left-color:var(--bad-bd)}}
.finding-copper{{border-left-color:var(--copper-bd)}}
.finding-mut{{border-left-color:var(--input-border)}}
.finding-head{{display:flex;flex-wrap:wrap;align-items:flex-start;justify-content:space-between;gap:.45rem .8rem;margin-bottom:.45rem;padding-bottom:.45rem;border-bottom:1px solid var(--line)}}
.finding-title{{display:flex;flex-direction:column;gap:.2rem;min-width:0}}
.finding-badges{{display:flex;flex-wrap:wrap;align-items:center;gap:.35rem}}
.finding-body p{{margin:.35rem 0}}
.finding-trace{{margin:.55rem 0 0;background:var(--surface-alt);border-color:var(--line)}}
.dl-list{{display:grid;grid-template-columns:minmax(100px,150px) 1fr;gap:.28rem .8rem;margin:.45rem 0 0;font-size:.88rem}}
.dl-list dt{{font-weight:700;color:var(--heading)}}
.dl-list dd{{margin:0;color:var(--ink);overflow-wrap:anywhere}}
.ev-list{{list-style:none;margin:.6rem 0;padding:0;display:flex;flex-direction:column;gap:.55rem}}
.ev-item{{background:var(--card);border:1px solid var(--line);border-left:3px solid var(--teal);border-radius:2px;padding:.65rem .85rem}}
.ev-extracted{{background:var(--warn-bg);border:1px solid var(--warn-bd);border-left:4px solid var(--warn-bd)}}
.ev-meta{{display:flex;flex-wrap:wrap;align-items:center;gap:.35rem .65rem;font-size:.88rem;color:var(--mut);margin-top:.2rem}}
.tl-list{{list-style:none;margin:.6rem 0;padding:0 0 0 .85rem;border-left:2px solid var(--line-strong);display:flex;flex-direction:column;gap:.65rem}}
.tl-item{{background:var(--card);border:1px solid var(--line);border-radius:2px;padding:.6rem .85rem;display:grid;grid-template-columns:minmax(95px,130px) 1fr;gap:.35rem .85rem;align-items:start}}
.tl-item.is-tentative{{background:var(--tl-warn-bg);border-color:var(--warn-bd);border-left:3px solid var(--warn-bd)}}
.tl-date{{font-weight:700;color:var(--heading);font-size:.88rem;font-variant-numeric:tabular-nums}}
.tl-body{{font-size:.93rem}}
.task-list{{list-style:none;margin:.5rem 0;padding:0;display:flex;flex-direction:column;gap:.55rem}}
.task-item{{background:var(--card);border:1px solid var(--line);border-left:3px solid var(--teal);border-radius:2px;padding:.65rem .85rem}}
.task-item.is-done{{background:var(--surface-alt);border-left-color:var(--ok-bd)}}
.task-form{{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;margin-top:.45rem}}
.task-form input{{flex:1 1 200px;width:auto;padding:.38rem .55rem;font-size:.9rem}}
.check-item{{border-bottom:1px solid var(--line);padding:.4rem 0;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:.3rem .65rem}}
.check-item:last-child{{border-bottom:0}}
.check-list{{list-style:none;margin:0;padding:0}}
.panel-gap{{margin-top:1rem}}
.q-card{{background:var(--card);border:1px solid var(--line);border-left:3px solid var(--line-strong);border-radius:2px;padding:.8rem 1rem;margin:.6rem 0}}
@media(max-width:760px){{.findings-table tr.finding-card > td.finding-head{{grid-template-columns:minmax(0,1fr);grid-template-areas:"title" "badge" "code"}}.findings-table td.finding-head > .badge,.findings-table td.finding-head > code.hint{{justify-self:start}}.tl-item{{grid-template-columns:1fr}}.dl-list{{grid-template-columns:1fr}}.layout{{flex-direction:column}}.sidebar{{display:none}}.mnav{{display:block;background:var(--chrome-bg2);border:0;border-radius:0;padding:0;margin:0}}.mnav-btn{{display:flex;align-items:center;gap:.5rem;width:100%;list-style:none;border:0;border-top:1px solid var(--sidebar-rule);background:var(--chrome-bg);color:var(--chrome-ink);padding:.65rem 1rem;font:inherit;font-weight:700;cursor:pointer}}.mnav-btn::after{{content:"▾";margin-left:auto}}.mnav[open] .mnav-btn::after{{content:"▴"}}.mnav-btn:hover{{background:var(--chrome-bg2)}}.mnav-btn:active{{background:var(--navy-act)}}.mnav-btn:focus-visible{{outline:3px solid #fff;outline-offset:-4px;box-shadow:none}}.mnav-list{{padding:.6rem}}.mnav-list a{{display:flex;gap:.55rem;align-items:center;color:var(--nav-ink);text-decoration:none;padding:.5rem .6rem;border-radius:2px;margin:.1rem 0;font-size:.9rem}}.mnav-list a:hover{{background:var(--nav-hover);color:var(--chrome-ink)}}.mnav-list a[aria-current="page"]{{background:var(--teal-btn);color:var(--btn-ink);font-weight:700;box-shadow:inset 3px 0 0 var(--nav-active-bar)}}.mnav-list svg{{flex:0 0 18px;opacity:.92}}.mnav-list :focus-visible{{outline:3px solid #fff;outline-offset:2px;box-shadow:0 0 0 2px var(--navy)}}.main{{padding:1rem}}.topbar{{flex-wrap:wrap}}.brand small{{display:none}}.brand{{white-space:nowrap;font-size:1rem}}.topbar nav{{gap:.7rem;font-size:.9rem}}}}
@media print{{
  :root,[data-theme="obsidian"],[data-theme="parchment"]{{--bg:#fff;--card:#fff;--surface-alt:#f2f2f2;--field-bg:#fff;--ink:#111;--heading:#111;--mut:#333;--line:#999;--line-strong:#333;--rule-strong:#111;--teal:#111;--copper:#111;--copper-bg:#fff;--copper-bd:#333;--ok:#111;--ok-bg:#fff;--ok-bd:#333;--warn:#111;--warn-bg:#fff;--warn-bd:#333;--bad:#111;--bad-bg:#fff;--bad-bd:#333;color-scheme:light}}
  html,body{{background:#fff;color:#111;font-size:11pt;color-scheme:light}}
  .topbar,.sidebar,.mnav,.skip,.theme-switcher,.tabs{{display:none !important}}
  .layout{{display:block;min-height:auto}}
  .main{{max-width:none;padding:0;margin:0}}
  .findings-table{{border:0;background:transparent}}
  .card,.kpi,.docket-head,.kpi-strip,.finding-card,.ev-item,.tl-item,.task-item,.q-card,fieldset,details,table,.notice,.err,.okbox{{break-inside:avoid;border-color:#555;background:#fff;color:#111}}
  a{{color:#111;text-decoration:underline}}
  th{{background:#eee !important;color:#111 !important}}
  .hero{{background:#fff;color:#111;border:2px solid #111}}
  .hero h1,.hero p,.hero a{{color:#111}}
}}
"""


def _icon(path: str) -> str:
    return (f'<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{path}</svg>')


ICONS = {
    "home": _icon('<path d="M3 11 12 3l9 8"/><path d="M5 10v10h14V10"/>'),
    "case": _icon('<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>'),
    "pay": _icon('<rect x="2" y="6" width="20" height="12" rx="2"/><circle cx="12" cy="12" r="2.5"/>'),
    "contract": _icon('<path d="M6 2h9l5 5v15H6z"/><path d="M14 2v6h6"/>'),
    "discipline": _icon('<path d="M12 3v18"/><path d="M5 7h14"/><path d="M8 7l-3 6a3.5 3.5 0 0 0 6 0L8 7z"/><path d="M16 7l-3 6a3.5 3.5 0 0 0 6 0L16 7z"/>'),
    "grievance": _icon('<path d="M12 21s-7-4.6-9.3-9A5.4 5.4 0 0 1 12 6.3 5.4 5.4 0 0 1 21.3 12C19 16.4 12 21 12 21z"/>'),
    "ccma": _icon('<path d="M3 21h18"/><path d="M5 21V10l7-6 7 6v11"/><path d="M10 21v-5h4v5"/>'),
    "challenge": _icon('<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>'),
    "doc": _icon('<path d="M6 2h9l5 5v15H6z"/><path d="M9 13h7M9 17h7"/>'),
    "report": _icon('<path d="M4 20V10M10 20V4M16 20v-8M22 20H2"/>'),
    "source": _icon('<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V2H6.5A2.5 2.5 0 0 0 4 4.5z"/><path d="M4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5"/>'),
    "settings": _icon('<circle cx="12" cy="12" r="3"/><path d="M19 12a7 7 0 0 0-.1-1.2l2-1.6-2-3.4-2.4 1a7 7 0 0 0-2-1.2L14 3h-4l-.5 2.6a7 7 0 0 0-2 1.2l-2.4-1-2 3.4 2 1.6A7 7 0 0 0 5 12c0 .4 0 .8.1 1.2l-2 1.6 2 3.4 2.4-1a7 7 0 0 0 2 1.2L10 21h4l.5-2.6a7 7 0 0 0 2-1.2l2.4 1 2-3.4-2-1.6c.07-.4.1-.8.1-1.2z"/>'),
    "shield": _icon('<path d="M12 2 4 5v6c0 5 3.4 9.4 8 11 4.6-1.6 8-6 8-11V5z"/><path d="m9 12 2 2 4-4"/>'),
}

NAV = [
    ("overview", "Overview", "/app"),
    ("cases", "Cases", "/app/cases"),
    ("pay", "Pay and working hours", "/app/pay"),
    ("contracts", "Employment contracts", "/app/contracts"),
    ("discipline", "Dismissal & discipline", "/app/dismissal"),
    ("grievances", "Grievances", "/app/grievances"),
    ("ccma", "CCMA workspace", "/app/ccma"),
    ("challenge", "Case challenger", "/app/challenge"),
    ("documents", "Documents & evidence", "/app/documents"),
    ("reports", "Reports & bundles", "/app/reports"),
    ("sources", "Legal source library", "/app/sources"),
    ("settings", "Settings & privacy", "/app/settings"),
]

NAV_GROUPS = [
    ("WORKSPACE", NAV[0:2]),
    ("SCREENING & REVIEW", NAV[2:8]),
    ("EVIDENCE & OUTPUTS", NAV[8:10]),
    ("GOVERNANCE", NAV[10:12]),
]


def esc(v) -> str:
    return html.escape("" if v is None else str(v), quote=True)


def normalize_theme(raw: str | None) -> str:
    val = (raw or "").strip().lower()
    return val if val in VALID_THEMES else "system"


def safe_local_redirect(raw: str | None, fallback: str = "/app") -> str:
    """Allow only a single-leading-slash local path (reject //, scheme, ASCII controls, backslash)."""
    if not raw or not isinstance(raw, str):
        return fallback
    if not raw.startswith("/") or raw.startswith("//"):
        return fallback
    if "\\" in raw or any(ord(ch) < 0x20 or ord(ch) == 0x7f for ch in raw):
        return fallback
    parts = urlsplit(raw)
    if parts.scheme or parts.netloc:
        return fallback
    return raw


def set_theme_context(raw: str | None, next_path: str | None = None) -> tuple[Token, Token]:
    t_tok = _current_theme.set(normalize_theme(raw))
    n_tok = _current_next.set(safe_local_redirect(next_path, fallback="/app"))
    return (t_tok, n_tok)


def reset_theme_context(tokens: tuple[Token, Token]) -> None:
    t_tok, n_tok = tokens
    _current_theme.reset(t_tok)
    _current_next.reset(n_tok)


def get_theme() -> str:
    return _current_theme.get()


def get_theme_next() -> str:
    return _current_next.get()


def html_theme_attr(theme: str | None = None) -> str:
    selected = normalize_theme(theme) if theme is not None else get_theme()
    if selected in ("parchment", "obsidian"):
        return f' data-theme="{selected}"'
    return ""


def theme_switcher_html(next_path: str | None = None, theme: str | None = None) -> str:
    selected = normalize_theme(theme) if theme is not None else get_theme()
    target = safe_local_redirect(next_path if next_path is not None else get_theme_next(), fallback="/app")
    buttons = "".join(
        f'<button type="submit" class="theme-btn" name="theme" value="{value}"'
        f' aria-pressed="{"true" if selected == value else "false"}">{label}</button>'
        for value, label in (
            ("system", "System"),
            ("parchment", "Parchment"),
            ("obsidian", "Obsidian"),
        )
    )
    return (
        f'<form class="theme-switcher" method="post" action="/theme" aria-label="Display theme">'
        f'<span class="theme-switcher-lbl">Theme</span>'
        f'<input type="hidden" name="next" value="{esc(target)}">'
        f'{buttons}</form>'
    )


_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def fmt_sa_date(v) -> str:
    """ISO date -> South African readable date for display (data stays ISO)."""
    s = str(v or "")[:10]
    try:
        y, m, d = int(s[:4]), int(s[5:7]), int(s[8:10])
        return f"{d} {_MONTHS[m - 1]} {y}"
    except Exception:
        return s or "—"


def fmt_sast(v) -> str:
    """Stored UTC ISO timestamp -> Africa/Johannesburg (UTC+2) display string."""
    from datetime import datetime, timedelta, timezone

    s = str(v or "")
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone(timedelta(hours=2)))
        return f"{fmt_sa_date(dt.date().isoformat())}, {dt:%H:%M} SAST"
    except Exception:
        return fmt_sa_date(s)


def _render_nav_groups(active: str, q: str) -> str:
    groups = []
    for heading, items in NAV_GROUPS:
        links = "".join(
            f'<a href="{href}{q}"{" aria-current=\"page\"" if key == active else ""}>'
            f'{ICONS.get(key, ICONS["case"])}{esc(label)}</a>'
            for key, label, href in items
        )
        groups.append(
            f'<div class="nav-group"><div class="nav-group-label">{esc(heading)}</div>{links}</div>'
        )
    return "".join(groups)


def layout(title: str, content: str, active: str = "overview", demo: bool = False) -> str:
    q = "?demo=1" if demo else ""
    nav = _render_nav_groups(active, q)
    theme_attr = html_theme_attr()
    switcher = theme_switcher_html()
    return f"""<!doctype html><html lang="en"{theme_attr}><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} — Labour Shield</title><style>{CSS}</style></head><body>
<a class="skip" href="#main">Skip to main content</a>
<header class="topbar"><a class="brand" href="/">{ICONS['shield']} Labour Shield <small>Synthetic data only</small></a>
<nav aria-label="Modes"><a href="/guided">Guided mode</a><a href="/app">Professional workspace</a><a href="/app?demo=1">Demo data</a></nav></header>
<details class="mnav"><summary class="mnav-btn"><span aria-hidden="true">☰</span> Workspace menu</summary><nav class="mnav-list" aria-label="Compact workspace navigation">{nav}</nav></details>
<div class="layout"><aside class="sidebar" aria-label="Professional workspace navigation"><nav>{nav}</nav></aside>
<main class="main" id="main">{content}
<footer class="footer"><div>Single-user prototype. Synthetic data only, even after unlocking. No role-based access controls.
Professional legal validation is outstanding. This is not legal advice. No CCMA endorsement or production use.
<a href="/app/settings">Privacy limits</a></div>{switcher}</footer>
</main></div></body></html>"""
