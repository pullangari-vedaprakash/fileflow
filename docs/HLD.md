# High-level design

A user may close the browser before an image resize or PDF render finishes. FileFlow gives the user a durable job ID, validates ownership on every read and lets workers do CPU-intensive work outside HTTP request handling. Users can return to see progress, download results or replay a failed job.

```mermaid
flowchart LR
  UI[React] -->|HTTPS| API[FastAPI replicas]
  API -->|metadata and outbox| SQL[(PostgreSQL)]
  API <-->|limits, cache and updates| R[(Redis)]
  API <-->|validate and copy| S[(Private objects)]
  UI <-->|short-lived links| S
  W[Worker replicas] <-->|claim and finalize| SQL
  W <-->|ready, delayed and events| R
  W <-->|originals and outputs| S
  W --> C[Bounded child per slot]
  API -->|WebSocket| UI
  O[Operator or Prometheus] -->|separate bearer| API
```

## Boundaries and scale

| Component | State and failure boundary | Scaling constraint |
| --- | --- | --- |
| React | Access token in memory, refresh cookie, owner data rebuilt from REST | Reconnects and periodic refresh add read load. |
| API | Shared sessions in SQL, independent latency histograms | Scrape each process. Bound SQL connections across replicas and size uploads for memory. |
| PostgreSQL | Authoritative admission, leases, attempts, outbox and results | A global transaction lock serializes admission. Aggregate dashboard reads grow with history. |
| Redis | Ordered runnable and delayed IDs, disposable counters and file counts, Pub/Sub | Loss resets counters. Repair rebuilds queues. Check command budgets before increasing polling. |
| Object storage | Original bytes and separate output prefixes | Signed links transfer download traffic away from the API. Staging still costs a copy and validation read. |
| Workers | Each runs consumers, heartbeat, recovery and maintenance | More slots increase memory and native decoder contention. Two slots per process by default. |

## Reliability model

A successful submission commits metadata and the publication obligation together. Until Redis recovers, a committed job may be invisible to consumers. A second failure after a worker uploads bytes can leave unreachable objects. PostgreSQL fencing controls result visibility and a sweep reclaims abandoned prefixes. A client cannot infer completion from an upload or a socket message alone.

New work is limited before admission. Once accepted, work survives an API restart. A healthy coordinator, available dependencies and durable SQL and object data are required for progress. FileFlow does not replicate these services itself. No availability target has been established.

Start capacity planning with the [measured local runs](BENCHMARKS.md). Increase workers only while wait time improves enough to justify CPU and memory. Before a larger pool, measure query plans, pool saturation, reconciliation traffic and oldest queued age. Move repeated full-history aggregations into rollups and separate maintenance from consumers if those costs dominate.

