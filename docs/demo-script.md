# Demo script (5 minutes)

Runs on a laptop with the fake LLM, so no API key and no cost. Start state: the stack is up
(`docker compose up --build -d`) and the synthetic files exist
(`cd backend && uv run python ../data/synthetic/generate.py`). Open http://localhost:5173.

Users are dev stubs: type any name and pick a role. The demo uses four people so the
maker-checker rules are visible: **olivia** (ClientOps), **ana** and **ben** (Analysts),
**lou** (Lead).

## 0:00 to 0:30 — the problem

"A pension fund moves to us from another custodian. It brings years of transactions in that
custodian's format: German headers, Excel, odd date formats. Northern Trust said its agent cut
this preparation from about 2.5 weeks to 3 days. This is my version of that pipeline, built so a
risk team could sign it off."

## 0:30 to 1:30 — upload and the proposed mapping (olivia, then ana)

1. Sign in as **olivia** (ClientOps). New case: `PENSION-DEMO`, prior custodian `Custodian B`.
2. Upload `data/synthetic/out/custodian_b_umsaetze.csv`. The status moves from RECEIVED through
   profiling to MAPPING PROPOSED while the worker runs.
3. Switch to **ana** (Analyst), open **Mapping**. Point out:
   - Each target field shows its source column, the transform ops (date format, decimal comma,
     lookup for transaction types), a confidence and the model's reason.
   - The preview applies the mapping to sample rows before anyone approves it.
   - "The model saw headers, column statistics and up to 8 masked samples per column, never the file. It proposes; it does not
     transform the data."

## 1:30 to 2:15 — maker-checker on the mapping

1. As ana, change one rationale and **Save as new version**. Try **Approve mapping**: refused,
   "you proposed or edited this mapping; another person must approve it".
2. Switch to **ben**, approve. The worker transforms all 400 rows with deterministic code.

## 2:15 to 3:30 — exceptions (ana)

1. Back as ana, the case shows `12 errors open`. Open **Review rows**.
2. Filter ERROR. Reasons are specific: bad security check digit, unknown currency `USX`, amounts
   that do not reconcile, duplicate reference.
3. Double-click a currency cell, change `USX` to `USD`: the row is re-validated by the same rules
   and turns OK. Every change is stored with before and after values.
4. A WARN row (long settlement) cannot be fixed, only accepted with a note.
5. Try **Submit for approval** with errors open: refused with the count.

(To save time in a live demo, fix the remaining rows before the call or with the API; say so.)

## 3:30 to 4:15 — go-live (lou) and export

1. Submit as ana. Switch to **lou** (Lead), **Approve go-live**.
   - Show that a lead who touched the case cannot approve it (sign in as a lead named `ana`).
   - **Send back** needs a comment.
2. After approval the worker writes the export. **Download CSV** and **Manifest**: row count,
   SHA-256 of the CSV, source file hash, mapping version, who submitted and who approved.
3. Mention formula-injection escaping: a cell typed as `=HYPERLINK(...)` is exported as text.

## 4:15 to 4:45 — reuse and audit

1. New case, upload the same custodian layout again: "Reused approved mapping v1, no model
   call". The second client from a custodian costs nothing in tokens and needs no mapping review.
2. Scroll the **Audit timeline**: every step, actor and count, with "hash chain intact" (each event
   includes the hash of the previous one, so an edited row in the table breaks the chain).

## 4:45 to 5:00 — how I know it works

"The eval runs the whole path on a golden set: F1 per field, each planted error must be caught by
its own rule, at most 2% false alarms. With real Claude, prompt v1 passed 1 of 2 runs because the
model 'fixed' a bad currency with a lookup. I changed the validator so a lookup on a free-text
field is rejected whatever the model says, and v2 passed 3 of 3."
