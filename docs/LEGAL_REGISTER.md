# Legal source & rule coverage register (Phase 5)

Verification is reported in seven separate levels per source (provenance,
file integrity/SHA-256, text extraction, effective-date checking, rule
implementation, independent legal review, practitioner validation). Live detail:
`/app/sources`. **No rule below is practitioner-validated.**

| Rule / capability | Primary source (locator) | Status |
|---|---|---|
| National floor per ordinary hour in ZAR, standard/farm/domestic 30.23, EPWP 16.62 | NMW Act 9 of 2018 ss3–5, [GG 54075 R.7083 pp.3–4](https://www.gov.za/sites/default/files/gcis_document/202602/54075rg11941gon7083.pdf) | Binding 1 March 2026. Pack checked through 27 December 2026. Dates outside that window are unavailable. |
| Contract Cleaning, confirmed SD1 direct hourly Area A R33.27 or C R30.33 | Same notice item 3 p.5 | Confirm duties, work municipality, exclusions and council scope. Refer 24 or fewer hours per month for review (SD1 clauses 1–2). KZN Area B requires BCCCI review. Other sector and collective rates need separate verification. |
| Weekly learner allowance by NQF exit level and credits already earned | Same notice Schedule 1 item 2(d) and Schedule 2 p.4, [Skills Development Act ss17–18](https://www.gov.za/documents/skills-development-act), [SD5](https://www.labour.gov.za/DocumentCenter/Pages/Sectoral-Determination-5---Learnerships.aspx) | Full weekly allowance for confirmed new entrants with active registered agreements only. Review existing employment, apprentices, partial weeks, unlisted bands and any higher qualified wage percentage separately. |
| BCEA ordinary hours s9(1) default limits of 45/week, 9/day (≤5 days), 8/day (>5 days) | BCEA 75/1997 ss6–9, PDF pp.7–8 | Only after checking earnings and confirming standard scope. Review s6(1) categories, s6(2) emergency work, variations and agreements separately. |
| Statutory earnings above R261,748.45 from 1 April 2025 through 30 April 2026 | [GG 52232 R.5970 p.3](https://www.labour.gov.za/DocumentCenter/Regulations%20and%20Notices/Notices/Basic%20Conditions%20of%20Employment/Basic%20Conditions%20of%20Employment%20Act%20Determination%20Earnings%20Threshold%202025.pdf#page=3) | Earlier dates unavailable |
| Statutory earnings above R269,600.90 from 1 May 2026 | [GG 54544 GN 7384 p.3](https://www.labour.gov.za/DocumentCenter/Regulations%20and%20Notices/Notices/Basic%20Conditions%20of%20Employment/Basic%20Conditions%20of%20Employment%20Act_Determination%20Earnings%20Threshold2026.pdf#page=3) | Signed determination controls over the conflicting 21 April statement |
| Dismissal procedure checklist (notice, opportunity to respond, representation, language, investigation; sanction/consistency as considerations only; misconduct-only scope) | Code of Practice: Dismissal, Gazette 53294 (Notice 3470, effective 4 September 2025, repealed Schedule 8 & 1999 Code), item 5(1) printed 6 / PDF 4, items 9–10 printed 8 / PDF 6, item 11 printed 9 / PDF 7. Item 7 concerns reasons, printed 7 / PDF 5 | Implemented as misconduct-only completeness checklist in both `/app/dismissal` and `/guided/journey/dismissed` (incl. `sanction_consideration_recorded` and `dismissal_ground` routing); practitioner validation outstanding |
| LRA s191 referral periods (dismissal 30d; ULP 90d) | LRA 66/1995 s191(1)(b), PDF p.155 | Implemented as TENTATIVE dates |
| CCMA Rule 3 counting (calendar days; first excluded/last included; weekend/holiday roll-forward) | Gazette 55620 GN 4208, printed p.302 (OCR) | Rules-counting verified; **commencement/transitional unverified** → tentative only; statutory periods per Interpretation Act s4 footnote distinguished |
| BCEA s29(1) contract particulars screen (presence-only, not substantive-lawfulness certification) | BCEA 75/1997 ss28–29 (GG 18491, printed p.28 / PDF p.15); risk cues cite s20(2) (PDF p.12), ss6–9 (PDF pp.7–8) and NMWA s5(1)(b)–(c) (GG 42060, PDF p.10) | Implemented (candidate clauses + non-conclusive review cues; s28(1) <24h/month and s28(2) <5 staff / domestic exclusions noted; optional probation not flagged missing); human confirmation required |
| Grievance handling / harassment escalation | EEA 55/1998 + Harassment Code listing (Gazette 46056) | Escalation-only; clause-level verification outstanding |
| POPIA-informed vault design | POPIA 4/2013 | Design input only; **no compliance claim** |
| Parental leave (Van Wyk [2025] ZACC 20) | CGE gov.za summary only | **Gap** — judgment operative order not retrieved; calculators disabled |
| Official CCMA forms | ccma.org.za (links noted in spec) | **Gap** — no forms reproduced/fabricated; links only after verification |

Bounded Phase 5 re-attempts (gov.za search, SAFLII, CCMA notice/Rule pages):
Van Wyk text, NMW historic rates and CCMA commencement could
not be retrieved from accessible primary text; classifications above therefore
remain `unavailable`/`tentative`/`manual_review` as shown.

Both determinations under s6(3) exclude only ss9–12, 14–16, 17(2) and 18(3) on strict excess.
Equality does not trigger exclusion. Section 13 is absent from both lists. Section 7 duties
and any applicable contractual or collective protections remain relevant. Check regular annual
remuneration before employee deductions, excluding employer contributions, transport and
subsistence allowances, achievement awards and overtime pay. Gross or cost-to-company totals
without a verified breakdown cannot establish coverage. Check the relevant Gazette and Act
registry records before relying on the hours screen. PDF hashes identify the BDR-01 evidence copies.

The wage checker compares supplied figures. Confirm NMW coverage, applicable exemptions and
ordinary cash before deductions. Exclude overtime, enabling allowances and benefits in kind
(subject to sector provisions), bonuses, tips, gifts and other prescribed exclusions.
Check higher contractual, sectoral and collective terms, party coverage and extension dates.
An unresolved scope blocks a favourable wage result. A shortfall on the figures can still
be shown conditionally. Daily minimum hours, deductions, payroll reconstruction and
determining disputed coverage are outside this screen. Both NMW source PDFs and registry
entries must match the reviewed pack. Historical GG 52053 was checked for context during
BDR-02 and remains outside the installed rate pack.
