# FileFlow architecture through Phase 3

PostgreSQL is the durable source for jobs, attempts, deadlines, ownership, results, history and pending delivery. Redis is a rebuildable scheduler and a transient notification channel. All Phase 2 execution used loopback infrastructure.

```mermaid
flowchart LR
  app[React workspace] -->|REST| api[FastAPI replicas]
  api -->|transaction| pg[(PostgreSQL)]
  api -->|limits and file count| redis[(Redis)]
  pg -->|outbox| coordinator[Coordination loop in each worker]
  coordinator -->|project and reconcile| redis
  redis -->|priority pop| slots[Worker slots]
  slots -->|claim, renew, publish| pg
  slots --> child[Bounded subprocess]
  child <-->|read and write| objects[(Object storage)]
  api <-->|verify originals| objects
  app <-->|signed URLs| objects
  slots -->|Pub/Sub| redis
  redis --> api
  api -->|authenticated socket| app
```

## From submission to a visible result

```mermaid
sequenceDiagram
  participant U as Browser
  participant A as API
  participant P as PostgreSQL
  participant D as Dispatcher
  participant R as Redis
  participant W as Worker
  participant S as Object storage
  U->>A: POST /api/jobs/ with Idempotency-Key
  A->>P: Lock admissions, check key, owner and capacity
  A->>P: Commit job, history and pending outbox row
  A-->>U: Job ID after optional immediate dispatch
  D->>P: Lock pending rows and current jobs with SKIP LOCKED
  D->>R: Project current status onto ready and delayed indexes
  D->>P: Mark published or schedule another delivery
  W->>R: ZPOPMAX
  W->>P: Conditional claim and insert attempt in one transaction
  W->>S: Read source and write under job/attempt prefix
  W->>P: Lock current unexpired attempt and commit results with completion
  W->>R: Publish committed progress
  U->>A: Fetch owned results and temporary URLs
```

### Submission and delivery

A serial job ID is the logical identity. A unique user and request-key index makes retries of the same payload return that job, including after completion. A different payload using that key returns 409. Fingerprints cover file ID, sorted operations, normalized priority and validated parameters. With no key, identical unkeyed submissions coalesce only while active. Separate keys intentionally allow independent work. The upload form keeps one key per request payload.

A short transaction-scoped PostgreSQL advisory lock serializes admissions, including manual retries. Counts include QUEUED, PROCESSING and RETRY_WAIT, so repeated retries cannot bypass the per-user and global bounds. The trade-off is serialized job creation. Claiming, processing and completing work remain independent.

The SQL trigger records a durable event on insert or status change. Each dispatcher locks up to 32 pending events and their jobs, skips locked rows and projects the **current** state. An older event cannot restore a cancelled job. Publication failures stay pending with capped exponential delays. A completed Redis pipeline followed by a lost SQL acknowledgement can repeat harmless set operations. Reconciliation scans active rows in batches of 100 and uses ZSCAN to remove stale or malformed members. A pop followed by a worker crash before claim is repaired even when the original event was acknowledged. Projection races are eventually repaired. Claims always consult PostgreSQL.

### Scheduling

For a job of weight w created at UTC timestamp c and an aging rate r, its effective score at time t is w + r(t − c). The common term rt can be omitted. Redis stores w − rc and pops the largest score. HIGH, NORMAL and LOW start at 100, 50 and 20. Fixed-width inverted serial IDs break equal scores in FIFO order. At default r = 1, a low job ties a new high job after 80 seconds. Higher r gives earlier promotion. Replicas must agree on the rate. This prevents an unbounded stream of fresh arrivals overtaking older eligible jobs if clocks agree, prior work is finite and consumers continue making progress. It does not guarantee a finish time. Retries keep original creation time.

### Attempts and recovery

```mermaid
stateDiagram-v2
    [*] --> QUEUED
    QUEUED --> PROCESSING : exclusive claim
    QUEUED --> CANCELLED : locked owner cancellation
    PROCESSING --> COMPLETED : fenced result commit
    PROCESSING --> RETRY_WAIT : transient error or expired lease
    RETRY_WAIT --> QUEUED : deadline reached
    PROCESSING --> FAILED : permanent or exhausted
    FAILED --> QUEUED : authorized replay with capacity
```

The diagram shows current application transitions. The revision 002 history trigger also permits legacy repair edges used before Phase 2. The 003 migration requeues pre-lease processing and delayed rows once. Old workers must be stopped before upgrading.

Each process registers with a random identity. Its fixed number of consumers acquire Redis members independently. A conditional update of QUEUED creates a UUID attempt and lease in the same transaction. A partial unique index permits one unfinished attempt per job. Every third of the lease interval the worker renews only unexpired active tokens using database time. The worker row shows one representative job. Attempts carry the complete mapping.

Progress is conditional on job, token, status and deadline. Finalization locks the job and rechecks the lease before committing attempt outcome, results and status together. Each output must have its job and attempt prefix. A partial unique index enforces one new result of a type per job. Legacy results are preserved. Old children can finish physical work but cannot publish into another attempt. Competing recovery scans use database locks and never rely on worker clocks. An expired lease consumes one attempt. Stale worker registrations are marked DEAD independently. Shutdown stops new consumption and drains active tasks under continued renewal.

The delivery model is **at least once** under eventual service recovery, running coordinators and durable retained data. Execution can repeat. Only one winning result set becomes visible. An object write and a database transaction cannot commit atomically.

### Retry policy and dead letters

For failure n starting at 1, the retry window is min(RETRY_CAP, RETRY_BASE × 2^(n−1)). Equal jitter chooses a delay uniformly between half and all of the window. The stored retry_at and attempt delay survive a restart. A separate Redis sorted set indexes deadlines. The coordinator checks due entries against PostgreSQL before requeueing. An attempt never sleeps through backoff. Missing inputs or storage errors, timeouts and crashed workers consume a limited transient budget. Invalid content, checksum mismatch and processing bounds reported as permanent fail immediately.

FAILED is the durable DLQ. List it with GET /api/jobs/?state=FAILED. GET /api/jobs/{id}/attempts returns owner-scoped timestamps, classifications, delays and sanitized reasons. POST /api/jobs/{id}/retry requires a live owned file and capacity. It starts a fresh budget on the same logical job without erasing attempts. Invalid sources may need a corrected upload and a new job.

### Resource limits, security and cleanup

- The API rejects oversized or unbounded POST requests. Multipart and staging completion validate 50 MiB maximum by default, extension, MIME where available, signatures, decoder bounds and checksums. Repeated identical files with the same sanitized name reuse a live record within one account. The worker verifies non-null checksums. Prior files can have no checksum.
- Direct PUTs expire in five minutes. Completion derives the staging path from the owner, validates size and reads the bytes before writing a new private UUID key. A replay cannot overwrite a verified original. Staging storage usage can temporarily exceed the declared size. Original downloads expire after 10 minutes and result URLs after an hour. Treat them as bearer capabilities.
- Reads from object storage use bounded chunks. Decoding still uses full buffers. Independent small image transforms can run two at a time when input is at most 4 MiB and two million pixels. Larger images and PDFs run sequentially. Each slot uses a killable child. Linux allows 768 MiB of additional virtual mappings and bounds CPU time. Compose also limits each worker to two CPUs and 2 GiB. Windows uses wall deadlines, file and dimension limits.
- Cleanup is opt-in, enabled for local development and tests. A pre-write garbage record protects original uploads until the file commit. Staging and deleted originals have durable cleanup records. A minute-based sweep removes due objects and failed attempt prefixes after the retention interval and timeout safety margin. Successful results are retained. Outbox and history rows currently remain for audit. No bucket-wide deletion is performed.
- A Redis Lua counter sets an expiry on the first request of each 60-second window. Authenticated operations share a user budget across replicas. IP limits cover login, registration, refresh, upload, presigning and socket handshakes. Windows allow boundary bursts and reset on Redis data loss. Rate and pending limits return 429. Global capacity or unavailable write admission returns 503. Responses include Retry-After. Authenticated GETs remain available when Redis is down. Logout remains available.
- Redis caches only the owner-scoped file count. Upload and deletion invalidate it. Errors fall back to SQL. A concurrent fill or failed invalidation can leave a count stale until TTL expiry. Job state, sessions, authorization and signed links are never cached.
- Access tokens require a session, subject and expiry. Rotation consumes the prior refresh digest transactionally. The cookie is HTTP-only and Secure outside debug mode. CORS uses explicit origins. The first socket frame carries the token. The server checks session ownership before events, and REST refreshes on reconnect, terminal events and a 20-second interval. Use explicit trusted proxies for meaningful IP limits.

### Redis command scope

The implementation uses standard sorted sets, Lua counters, expiring strings, nontransactional pipelines and Pub/Sub. Public [compatibility notes](https://upstash.com/docs/redis/overall/compatibility), [ZPOPMAX](https://upstash.com/docs/redis/sdks/py/commands/zset/zpopmax), [ZSCAN](https://upstash.com/docs/redis/sdks/py/commands/zset/zscan) and [EVAL](https://upstash.com/docs/redis/sdks/py/commands/scripts/eval) informed the command review. Only Redis 7 on loopback was exercised. No managed connectivity, provider-specific command limits or quota behavior was tested.

### Failure scenarios

| Interruption | Durable state and recovery |
| --- | --- |
| Job transaction rolls back | Neither the job nor its outbox event is visible. |
| Redis fails after commit | Pending delivery retries project the current SQL state. If publication succeeded but acknowledgement failed, the same member can be written again safely. |
| Redis loses a queue or a consumer dies after a pop | The reconciliation pass restores eligible SQL rows and removes stale or invalid members. Claim checks reject duplicate deliveries. |
| Worker dies after claiming | The lease expires. Recovery closes the abandoned attempt and schedules a retry or marks the job FAILED when the budget runs out. |
| Old child uploads late | Attempt paths isolate objects. Fencing prevents publication. Cleanup can reclaim failed prefixes after the safety interval. |
| Cancel and claim overlap | Only the first transition from QUEUED succeeds. Cancellation cannot interrupt an acquired lease. |
| Storage deletion fails | Cleanup leaves the record for a subsequent sweep. Reads and authorization use database state. |
| Redis admission counters are unavailable | Protected writes return 503 before acceptance. Reads can use SQL. Counter data loss resets the rate window. |

See the [Phase 2 report](../reports/PHASE_2_ACCEPTANCE.md) for fault injection, Docker overlap checks and remaining dependency risk.

## Operational visibility

```mermaid
flowchart LR
  O[Operator browser] -->|token held in memory| D[GET /ops/data]
  P[Prometheus] -->|operator bearer| M[GET /metrics]
  D --> V[Shared snapshot]
  M --> V
  V --> S[(PostgreSQL)]
  M --> H[Process histogram and Linux counters]
  A[API requests] --> J[JSON events]
  W[Worker attempts] --> J
```

The shell at /ops contains no global data. Authorization is separate from account sessions and disabled until configured. SQL snapshot values span the database. Request counts and the response-header latency histogram reset per API process. Status classes bound label cardinality. Do not sum repeated database gauges across replicas. A request log links the incoming correlation UUID to the job ID, and the worker records a stable job correlation alongside each attempt.

The liveness route avoids external I/O. Readiness checks the expected schema, Redis and bucket within a shared three-second budget. Heartbeat freshness is measured separately. An API can be ready while no worker is consuming. During an outage the snapshot may be unavailable. Use the probe response and logs to distinguish dependency failure from a dead process.

[Design](HLD.md) · [Detailed algorithms](LLD.md) · [Local measurements](BENCHMARKS.md) · [Fault exercises](TESTING.md)
