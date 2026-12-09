# Design trade-offs (one page)

**1. The LLM proposes the mapping; code transforms the rows.**
The model sees column headers, a column profile and up to 8 masked samples per column, and returns a mapping in
a fixed schema with allow-listed ops. A deterministic engine applies the approved mapping to
every row. *Gained:* cost and latency independent of file size (one call per new layout, zero for
a known one), reproducible output, unit-testable transforms, and very little client data sent to
the model. *Given up:* files whose meaning is not column-shaped (free-text memos that need
reading row by row) are out of scope; they would go to a separate, reviewed extraction step.

**2. Measure with F1 per field, not one average.**
A mapping that gets 12 of 13 fields right still corrupts a whole column, so the gate is the
*worst* field's F1 (target 0.95), plus "each planted error caught by the rule meant for it" and a
2% false-alarm cap. A run with several repetitions gates on the worst run. *Lesson from real
runs:* the model once mapped currency with a lookup `{USX: USD}`, silently correcting bad data
and hiding errors; an average-based metric would have passed it. The fix went into the validator
(lookups only on fields with a fixed value list), not only into the prompt.

**3. Human in the loop, twice, with maker-checker.**
A person approves every new mapping, and a lead approves go-live. The approver must differ from
the proposer, and the lead must not have touched the case. Submitted cases are frozen. *Cost:*
it is slower than auto-approve. *Why:* this data drives client statements and regulatory
reporting; an auditor needs a named approver and an audit trail, which a confidence score alone
cannot give. Auto-approve for a known custodian layout with a clean run is a later, measured
step.

**4. Masking before the model.**
Samples keep only their shape (digits become 9, letters x or X), so `A-565084` reaches the
model as `X-999999`: it learns the format, not the value. Short code values and dates stay
readable because the model needs them to build lookups and tell DD.MM from MM.DD. Masking free
text also defuses prompt injection hidden in comment fields. In production the model runs in
Microsoft Foundry inside the bank's tenant, so data does not leave it either way. *Given up:*
the model cannot use real values to guess meaning, which is why the profile carries types,
patterns and statistics.

**5. Modular monolith, not microservices.**
One team, one bounded context, moderate load. One API process plus one worker, with module
boundaries enforced by import-linter (domain imports nothing from adapters). *Gained:* one
deploy, one database transaction across steps (audit, outbox and state change commit together),
simple local runs. *Path out:* the worker and the export already talk through the queue, so
either can become its own service if load demands it.

**6. Postgres as the queue (MVP), Service Bus later.**
`SELECT ... FOR UPDATE SKIP LOCKED` with leases and an outbox in the same transaction as the
state change: no lost or duplicated jobs, no extra broker to run. Production swaps in Service Bus
behind the same port for dead-lettering and scale.

**7. What I would do next.**
A larger golden set from real (anonymised) custodian files; per-custodian accuracy dashboards;
SSO with Entra ID in place of the dev token; partitioned staging tables and retention jobs;
reconciliation of positions against cash, not only transaction-level checks.
