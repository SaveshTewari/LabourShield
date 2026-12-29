"""Performance measurements on the actual device (run: .venv/bin/python scripts/bench.py)."""
import os, resource, statistics, sys, time
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

t0 = time.perf_counter()
from fastapi.testclient import TestClient
from app.main import app
from app.rules import pay, dismissal
client = TestClient(app)
startup = time.perf_counter() - t0

def bench(fn, n=200):
    ts = []
    for _ in range(n):
        s = time.perf_counter(); fn(); ts.append((time.perf_counter() - s) * 1000)
    ts.sort()
    return ts[len(ts)//2], ts[int(len(ts)*0.95)]

p50, p95 = bench(lambda: pay.nmw_screen({"worker_category": "standard", "assessment_date": date(2026, 3, 1), "pay_amount": "30", "pay_basis": "hourly"}))
d50, d95 = bench(lambda: dismissal.assess_procedure({"notified_of_allegations": True}))
h50, h95 = bench(lambda: client.get("/healthz"))
rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
print(f"startup_s={startup:.2f} pay_p50_ms={p50:.2f} pay_p95_ms={p95:.2f} dismissal_p50_ms={d50:.2f} dismissal_p95_ms={d95:.2f} healthz_p50_ms={h50:.2f} healthz_p95_ms={h95:.2f} peak_rss_mib={rss:.0f}")
print(f"cpu={os.popen('grep -m1 \"model name\" /proc/cpuinfo').read().strip()} mem_total={os.popen('free -m | awk \"NR==2{print \\$2}\"').read().strip()}MiB")
