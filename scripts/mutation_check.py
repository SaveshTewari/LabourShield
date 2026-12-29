"""Phase 5 mutation check: apply temporary mutations, confirm targeted tests
detect each, restore originals. Writes nothing except docs/MUTATION_RESULTS.md
(via stdout capture by caller). Never leaves mutations in the tree."""
import subprocess
import sys

MUTATIONS = [
    ("NMW rate 30.23 -> 30.24", "app/rules/pay.py",
     'Decimal("30.23")', 'Decimal("30.24")',
     ["tests/test_rules_lead.py::test_nmw_boundary_exact"]),
    ("NMW comparator < -> <= (at-limit flips)", "app/rules/pay.py",
     "if rate < minimum:", "if rate <= minimum:",
     ["tests/test_rules_lead.py::test_nmw_boundary_exact"]),
    ("BCEA weekly limit 45 -> 46", "app/rules/pay.py",
     "if hours > 45:", "if hours > 46:",
     ["tests/test_rules_lead.py::test_hours_screen"]),
    ("CCMA anchor +1 day", "app/rules/ccma_dates.py",
     "return anchor + timedelta(days=int(n))", "return anchor + timedelta(days=int(n) + 1)",
     ["tests/test_rules_lead.py::test_ccma_dates_tentative_and_disputed"]),
    ("Dismissal missing -> never unknown", "app/rules/dismissal.py",
     "        if val is None:", "        if False:",
     ["tests/test_rules_lead.py::test_dismissal_procedure"]),
    ("Dashboard open tasks -> done tasks", "app/ui/workspace.py",
     'if t.get("status") != "done":', 'if t.get("status") == "done":',
     ["tests/test_phase4.py::test_task_lifecycle_and_dedupe"]),
    ("Threshold 269900.90 -> 200000", "app/rules/pay.py",
     'Decimal("269900.90")', 'Decimal("200000")',
     ["tests/test_rules_lead.py::test_threshold_unavailable"]),
    ("Host guard allowlist -> allow any host", "app/core/security.py",
     'return name in ALLOWED_HOST_NAMES', 'return True',
     ["tests/test_phase3.py::test_host_ok_strict"]),
    ("Host regex -> ^.*$ (any host)", "app/core/security.py",
     r'r"^(localhost|127\.0\.0\.1|testserver)(:[0-9]{1,5})?$"', r'r"^.*$"',
     ["tests/test_phase3.py::test_host_ok_strict", "tests/security/test_negative.py"]),
]

results = []
for name, path, old, new, tests in MUTATIONS:
    original = open(path, encoding="utf-8").read()
    assert old in original, f"anchor not found for {name}"
    try:
        open(path, "w", encoding="utf-8").write(original.replace(old, new, 1))
        p = subprocess.run([sys.executable, "-m", "pytest", *tests, "-q", "-p", "no:cacheprovider"],
                           capture_output=True, text=True, timeout=300)
        detected = p.returncode != 0
        results.append((name, "DETECTED" if detected else "SURVIVED"))
        print(f"{name}: {'DETECTED' if detected else 'SURVIVED'}")
    finally:
        open(path, "w", encoding="utf-8").write(original)
    # verify restoration
    assert open(path, encoding="utf-8").read() == original

detected = sum(1 for _, r in results if r == "DETECTED")
print(f"TOTAL {detected}/{len(results)} detected; tree restored")
