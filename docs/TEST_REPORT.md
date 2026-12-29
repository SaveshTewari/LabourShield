# Testing & verification report (Phase 5, 15 Dec 2026)

Device: Acer Extensa 2520, Intel i5-6200U, 3.6 GiB RAM, HDD, Python 3.12.
All tests self-authored by the single executing agent — engineering evidence,
**not** independent verification and not legal validation.

## Full regression suite
`.venv/bin/python -m pytest tests -q` → **369 passed, 0 failed, 0 skipped**
(398s, dominated by genuine Selenium browser tests). Phase 4 baseline was 360;
+5 security tests, +4 Phase 5 browser tests, +threshold boundary cases.

## Browser scenarios (Selenium, real clicks/typing/navigation)
Chromium 158 + ChromeDriver 158 (matched), Firefox smoke via Selenium Manager:

| Scenario | Result |
|---|---|
| Guided: underpaid full journey (Phase 4 test) | PASS |
| Guided: excessive hours, dismissed, warning, harassment, contract, grievance, CCMA prep (generic driver) | PASS |
| Professional: vault create → case create → assess → correct → reassess → task add/complete/reopen → evidence upload → document preview/DOCX download → bundle export → dashboard → lock → wrong-password rejection → demo isolation | PASS |
| Backup download + tampered-restore rejection (real file upload) | PASS |
| Firefox smoke (guided home + demo dashboard) | PASS |
| Mobile 390×844 no-horizontal-overflow (Phase 4 test) | PASS |

Defects found by browser tests and fixed: sticky case heading intercepted clicks
(heading made static); sticky topbar covered scrolled controls (scroll margins
added); demo cases page didn't seed demo vault (now seeds); CDP download
behaviour required for reliable downloads after a prior driver session.

## Mutation testing (`scripts/mutation_check.py`, tree restored & verified clean)
9 targeted mutations: **8 detected** (NMW rate, NMW comparator, BCEA 45h limit,
CCMA anchor +1d, dismissal missing-handling, dashboard task filter, threshold
amount after boundary-test strengthening, host regex). **1 survivor documented:**
nullifying the final allowlist return alone — the strict regex layer still
rejects evil hosts (defence in depth), so the suite correctly stays green.

## Performance (vs Phase 4 baseline)
Warm runs: startup **0.70–0.74s** (baseline 0.73s), peak RSS **57MiB** (57MiB),
pay-check p95 **0.01ms** (0.01ms), healthz p95 ~5.9ms. One cold/contended run
showed 3.07s startup immediately after the 7-minute suite; repeated warm runs
returned to baseline — no material regression.

## Not tested / gates outstanding
No human usability pilot; no penetration test; no independent security or legal
review; Firefox interaction limited to smoke (driver via Selenium Manager);
Safari/mobile Safari not available on this device.
