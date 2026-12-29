# Demonstration instructions (synthetic data only)

Start: `./scripts/run.sh` → http://127.0.0.1:8765

1. **Homepage** — Guided / Professional / Demonstration cards; notice banner.
2. **Demo workspace** (`/app?demo=1`): four seeded cases in the isolated demo vault.
   - *Demo A — repeated lateness:* open the case → conflicting March dates and a
     missing employee response are flagged; correct the response → “Saved” →
     re-run → Audit history shows both preserved assessment snapshots (see Settings for
     prospective workflow audit limits).
   - *Demo B — pay across the March 2026 change:* dashboard/pay check at R30.23 on
     1 Mar 2026 (in scope) vs 28 Feb 2026 (`unavailable`, historic rate not verified).
   - *Demo C — CCMA disputed date:* manual-review findings, no confirmed deadline;
     export the bundle from Reports (index + manifest hashes).
   - *Demo D — grievance (sensitive flag):* marked sensitive, visible in the ordinary open
     case list (single-user prototype, no multi-user role restrictions); bundle export demands
     explicit confirmation; documents suggest grievance templates only.
3. **Guided:** `/guided` → *I think I am being underpaid* → monthly amount + hours →
   review (answers travel in POST bodies, not URLs, and expire after 30 minutes or restart) →
   assessment → “Save as a case” (Demo vault) → opens in the workspace.
4. **Tasks:** on any case, “+ Task from …” under a finding, then complete/reopen it;
   watch the dashboard's *Open persisted tasks* follow.
5. **Vault:** Settings → demo reset deletes only the demo DB (including its cases and audit
   history); personal vault (synthetic data only, even after unlocking): Create →
   Unlock/Lock (locking blocks personal case decryption and dashboard counts, but cannot hide
   already-displayed pages or DB metadata), wrong password is rejected, encrypted backup
   download (copies the personal DB file even while locked; keep both passwords) + restore
   validation (validates into a temporary copy and discards it; tampered backups fail; live
   vault is never overwritten and passwords cannot be recovered).
Reset demo anytime via Settings → Reset demo data. See `docs/SECURITY_SUMMARY.md` for limits.
