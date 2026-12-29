# Guided mode — user manual

> **Synthetic data only, even after unlocking the personal vault.** Never enter
> real employee data. Single-user local prototype without role-based access
> controls; professional legal validation is outstanding; not production-ready
> and not legal advice.

Guided mode is for people with no labour-law knowledge. No account, no API key.

## Start
Open `/guided`, choose who this is for (employee, employer/manager, practitioner,
or someone helping another person), then choose a problem:
being underpaid, excessive hours, dismissed, a disciplinary warning, harassment/
unfair treatment, understanding a contract, raising a grievance, or preparing for
the CCMA.

## Answering
- One short step at a time, with a progress bar. Every question says **why** we ask.
- If you don't know, tick **“I don't know”**; if a question doesn't apply, tick
  **“Not applicable”**. Unknown is never treated as “no”, zero, or compliant.
  On the CCMA preparation journey, selecting one uncertainty checkbox overrides
  any entered field value (suppressing any deadline). On dismissal and grievance
  journeys, clear any entered value before ticking an uncertainty checkbox —
  combining both is rejected with nothing saved.
- Use **Back** any time; you can also step back from the review screen to correct
  earlier answers. Conditional questions appear only when relevant (e.g. your
  employee response text appears only if you said a response was obtained).
- Numbers and dates are checked as you go; mistakes are explained inline and your
  other answers are kept.

## Results
Each result explains, in plain language: what was found, why it matters, what
information was **missing**, which verified sources were used (expandable), an
**evidence checklist**, and practical next steps — including when to get
professional help. Harassment journeys prioritise safety and direct you to
qualified help rather than self-investigation; this single-user prototype
cannot provide private or role-restricted reporting.

## Saving
Guided answers are **unsaved** until you press “Save as a case”. Saving writes an
encrypted case payload (demo vault, or your personal vault — synthetic data only,
unlock it in *Settings & privacy* first). Plaintext metadata remains readable in
the local database file, and sensitive cases remain visible throughout the open
workspace. You can then open the case in the professional
workspace, correct information, re-run checks, create tasks, generate draft
documents (unencrypted downloads), and export evidence bundles.

## What guided mode does not do
It does not decide rights, guilt or sanctions, predict outcomes, file anything,
or replace a lawyer/practitioner. “Review an existing case” and “today's actions”
are preparation journeys only — they refer you to the professional workspace.

## Changing answers
Choose **Change** on review and use **Next** to return through the remaining
steps. Each tab carries its own answers in the page and sends them in POST
bodies. No draft is saved on the server. A form expires 30 minutes after
starting the journey or when the application restarts. Start again if a
form expires or an old link fails. Back and refresh may restore an earlier
form or ask to resubmit. Avoid repeating Save, which can create another case.

Close the tab when done. Saving or locking the vault does not erase a page
already shown. Browsers can retain forms, history entries and POST bodies.
Use fictional details only. See [privacy limits](SECURITY_SUMMARY.md).
