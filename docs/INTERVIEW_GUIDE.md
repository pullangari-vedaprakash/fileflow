# Explaining FileFlow in an SDE interview

## Opening answer

FileFlow accepts images and PDFs, validates them, stores private originals and returns a job ID. The user can close the browser while independent Python workers resize, compress, generate thumbnails, extract PDF text or render the first page. PostgreSQL owns job state. Redis orders runnable work and distributes progress. Object storage carries the large bytes. The React client follows progress over a WebSocket and repairs missed updates through REST.

My main reliability goal was that a committed job could be found again after queue loss and that only a current execution could publish results. I tested that with concurrent claims, a Redis restart and a worker process kill.

## Design questions and answers

### Why move processing out of the request?

A PDF render can occupy a CPU well beyond an interactive response time. A synchronous request would tie up API capacity and leave a client uncertain after disconnection. The asynchronous boundary gives the client a durable handle. The cost is additional state for scheduling, progress, cancellation, recovery and retries. FastAPI handles I/O while a disposable child handles native decoding under a deadline.

### Why use three storage systems?

PostgreSQL gives transactions, ownership joins, indexes, locks and constraints. Redis supports atomic ordered pops, distributed counters, short-lived counts and fan-out. Object storage handles binary content and signed transfers independently of database backups. The trade-off is that a SQL commit cannot atomically include Redis and object writes. The outbox handles one gap and garbage collection handles the other.

### Why use an outbox if the API can publish immediately?

Imagine committing a job and crashing before writing Redis. A trigger inserts a pending outbox row inside the same transaction as the job. The API tries to dispatch after commit. Every worker also runs a coordinator. Dispatchers lock a limited number of pending rows with SKIP LOCKED and project current job state. A historical enqueue event for a cancelled job removes its membership. A crash after writing Redis before acknowledgement can repeat the publication. The sorted-set member is stable, so the write converges.

### What happens if a worker dies immediately after ZPOPMAX?

The SQL row is still QUEUED. Reconciliation restores its ready membership. If the worker dies after claiming, a different mechanism applies. A heartbeat renews unexpired attempt tokens. Once the database deadline passes, recovery locks the row, closes the attempt and schedules a bounded retry. An obsolete token cannot renew or finalize even if the old child resumes.

### Can two workers execute the same job?

Repeated physical work is possible. The conditional QUEUED update and partial unique index allow one valid active attempt. Each attempt writes a distinct object prefix. The final transaction checks job ID, status, token and deadline under lock, verifies output prefixes and publishes result rows with a unique job and type. This is at-least-once execution with fenced publication. External side effects such as sending email would need their own deduplication.

### What protects concurrent requests and cancellation?

An owner-scoped idempotency key records a normalized payload fingerprint. Matching retries get the same ID. Conflicting key reuse returns 409. Without a key, matching active submissions coalesce. An explicit new key can create another intentional job. Cancellation locks an owned QUEUED row. Once the claim wins, cancellation fails. Starting a long-running task and promising arbitrary interruption would require another protocol.

### How does a low-priority job ever win?

Redis orders by weight minus arrival seconds times the aging rate. Adding the same current-time term to each score gives weight plus waited seconds times rate. At one point per second, the gap between HIGH 100 and LOW 20 closes against a newly arriving HIGH after 80 seconds. Earlier serial IDs win ties. Older high-priority work can still run first. Progress assumes finite preceding work and continuing consumers. The test advances timestamps with real Redis. It does not promise every job starts within 80 seconds.

### How do retries avoid causing a traffic spike?

A transient failure consumes an attempt and persists an equal-jitter deadline. At default settings the first window is 1–2 seconds and the second is 2–4 seconds. A delayed sorted set keeps future work separate. PostgreSQL confirms eligibility. Permanent validation errors stop early. Exhausted jobs stay in FAILED with their attempt trail. An authorized replay after repair resets the budget while keeping that history.

### Why both rate limiting and backpressure?

A request budget limits bursts by a caller. A Lua increment and expiry share that budget across API replicas. Even polite callers together can exceed available processing capacity. SQL serializes admissions and counts active jobs globally and per user. This yields explicit 429 or 503 responses with retry guidance. The serialized count is a throughput trade-off. A partitioned reservation model would require its own recovery rules.

### How do you secure direct uploads and downloads?

A presigned PUT targets an owner-bound staging key. The completion operation validates actual bytes and writes a separate verified original. Replaying a PUT cannot overwrite that original. The worker verifies its checksum. A download URL is a temporary bearer capability, so the API checks ownership before signing and excludes URLs from event logs. Limits on completed bytes do not prevent oversized temporary uploads.

### How does the UI remain consistent?

Redis Pub/Sub may drop events. A bounded per-socket queue also drops old messages under pressure. The browser authenticates in the first frame, reconnects and reloads authoritative data after ready, at terminal events and periodically. The backend revalidates sessions while sending. A stale file count is tolerable for its short TTL. A stale ownership check would violate a security boundary, so authorization is never cached this way.

### What would you investigate if users reported slow jobs?

Check readiness, active worker heartbeats, pending outbox events and queued versus delayed counts. High wait with normal processing time points toward admission, dispatch or insufficient consumers. Long processing times suggest CPU, memory or object I/O pressure. Compare request histogram percentiles across API processes. Follow the request UUID to a job and inspect attempts, lease expirations and sanitized failure reasons. A healthy API alone does not prove worker progress.

### Why did four workers fail to scale linearly?

The same eight-job workload rose from 14.52 to 26.60 jobs/min while average attempt time rose from 3.770 to 7.858 seconds. Startup and shared host resources are plausible contributors. I would profile CPU and storage, repeat with a warm pool and representative files, and check database pool contention before attributing the slowdown. Two workers delivered 23.93 jobs/min in this particular experiment.

### What alternatives would you consider?

A SQL-only queue with SKIP LOCKED would remove a projection but move polling and ordering into PostgreSQL. A managed queue could supply visibility deadlines and delivery retries, with different priority semantics and operating costs. A mature task framework could replace custom coordination but ownership, idempotency and transactional publication still require application design. At higher volume I would bound retained history, aggregate dashboard reads, separate CPU-heavy workloads, measure coordinator cost and evaluate reservations before sharding.

## Resume bullets

- Built a distributed FastAPI and React file processor supporting five image and PDF operations, with PostgreSQL transactional outbox delivery, Redis priority aging and attempt-fenced result publication.
- Increased local throughput from 14.52 to 26.60 jobs/min and reduced mean queue wait from 16.175 to 6.090 seconds across equivalent eight-job tests with one and four workers.
- Measured 66.74 requests/s with 179.09 ms P95 and zero errors across 1,000 authenticated job-list reads from eight concurrent local users.
- Automated crash and outage tests that recovered two outstanding jobs within 11 seconds of a worker kill in a local four-second lease configuration, and verified duplicate dispatch produced a single result.
- Implemented protected Prometheus metrics and a live operations dashboard, with 42 passing Python tests and Chrome coverage of retry, cancellation, real-time progress and restart recovery.

Use the [measurement definitions](BENCHMARKS.md) when discussing these numbers. They cover the local setup only.

