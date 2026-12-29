# Mutation testing results (Phase 5)

Runner: `scripts/mutation_check.py` — applies one mutation at a time, runs the
targeted tests, always restores the original file, and asserts restoration.

| # | Mutation | Targeted tests | Result |
|---|---|---|---|
| 1 | NMW rate R30.23 → R30.24 | test_nmw_boundary_exact | DETECTED |
| 2 | NMW comparator `<` → `<=` | test_nmw_boundary_exact | DETECTED |
| 3 | BCEA weekly limit 45 → 46 | test_hours_screen | DETECTED |
| 4 | CCMA anchor +1 day | test_ccma_dates_tentative_and_disputed | DETECTED |
| 5 | Dismissal missing → never `unknown` | test_dismissal_procedure | DETECTED |
| 6 | Dashboard open-tasks filter inverted | test_task_lifecycle_and_dedupe | DETECTED |
| 7 | Threshold R269,900.90 → R200,000 | test_threshold_unavailable (+exact-boundary cases) | DETECTED (after strengthening boundary tests; initially survived) |
| 8 | Host allowlist return → `True` | test_host_ok_strict | **SURVIVED — analysed:** strict regex layer independently rejects evil hosts, so this single-point mutant is behaviourally equivalent given the regex; defence in depth, not a live defect |
| 9 | Host regex → `^.*$` | test_host_ok_strict + security suite | DETECTED |

**8/9 detected.** Working tree verified clean of mutations after the run
(`git status` clean on all mutated files). Coverage is targeted, not a blanket
mutation score. Self-authored by the executing agent.
