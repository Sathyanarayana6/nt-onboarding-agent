# 12 — Scalability, Performance and Resilience

## Workload model

**No real figures are public. Every value is an [ASSUMPTION] to confirm (Q-2).**

| Metric | Assumed value |
|---|---|
| Onboarding cases per month | ~100 |
| Files per case | 1–20 |
| Rows per file | 10k typical, 5M max |
| Concurrent analysts | ~50 peak |
| API requests | < 50 req/s peak (review grid paging and edits) |
| LLM calls | 1 per **new** file format (~200/month), not per row |

## Scaling strategy

| Tier | Approach |
|---|---|
| Web | Static, 2+ replicas; trivially horizontal |
| API | Stateless, horizontal 2–10 replicas on HTTP concurrency |
| Worker | Horizontal 0–20 on queue depth (KEDA). One job per replica at a time; large files streamed with Polars (lazy and chunked), so memory is bounded |
| Postgres | Vertical first (D4 → D8). Partition `staged_row`. Read replica for audit and reporting queries if needed |
| Service Bus / Blob | Managed; far beyond the assumed load |

## Performance

- Review grid: server-side paging + keyset pagination; index on `(file_id, flag)`; only flagged rows are loaded by default.
- Bulk insert of staged rows with `COPY`, not row-by-row inserts.
- Approved mappings cached in memory per worker (keyed by version; invalidated on change).
- The biggest latency lever is **not calling the LLM per row** (ADR-002): 1M rows at ~1 s each would take days; the deterministic transform takes minutes.

## Resilience patterns

| Pattern | Where |
|---|---|
| Timeouts | Every outbound call (LLM 60 s, DB statement 30 s, Blob 30 s) |
| Retry with backoff + jitter | LLM 429/5xx, Service Bus transient errors, Blob |
| Circuit breaker | LLM port; when open, jobs go to `NEEDS_MANUAL_MAPPING` instead of piling up |
| Idempotency | `(job_id, step)` unique; export id; upload checksum |
| Dead-letter queue | After 5 deliveries; alert on-call; replay tool |
| Bulkhead | Separate queues for `jobs` and `exports`, so a large processing backlog does not block exports |
| Graceful degradation | LLM down → manual mapping UI still works; reporting sink down → export retained and retried |

## Single points of failure and mitigations

| SPOF | Mitigation |
|---|---|
| PostgreSQL | Zone-redundant HA (automatic failover ~60–120 s), PITR |
| Region | Single-region by design (internal tool). DR via geo-backups + IaC rebuild in the paired region |
| LLM endpoint | Circuit breaker + manual fallback; a secondary deployment in another region is possible [REC] |
| Entra ID | Global Microsoft service; outside our control |
| One bad mapping | Mapping approval required on first use + validation + eval gate |

## Disaster recovery

| Target [ASSUMPTION — confirm with business] | Value | How |
|---|---|---|
| RTO | 4 hours | Bicep redeploy to the paired region, geo-restore Postgres, GRS Blob failover |
| RPO | 15 minutes | Postgres geo-backup (PITR) and GRS replication lag |

DR is tested twice a year with a game-day: full restore into a staging subscription in the paired region, then replay an onboarding case end to end.

## Bottlenecks to watch

1. XLSX parsing of very large files (openpyxl is single-threaded): convert to CSV/Parquet first in the worker; cap at 1M rows per sheet [ASSUMPTION].
2. `staged_row` table bloat: partition and drop after retention.
3. Review UI with 100k+ flagged rows: group by reason, and support bulk actions per reason.
