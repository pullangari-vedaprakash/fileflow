# FileFlow Phase 2 acceptance

**Local verification passed all 14 functional gates.** Phase 2 awaits user review. One Python package advisory remains open. Phase 3 has not started.

Scope covers the working tree with Alembic revision 003, local PostgreSQL 17, Redis 7 and S3-compatible storage. The integration profile used Moto and a separate disposable Redis instance for outage tests. The development profile used S3Mock, nginx, the API and two worker containers. No managed endpoint, cloud credentials, cloud migration or deployment was tested or changed in Phase 2.

## Verification record

Run commands from the repository root using the isolated profiles in the [README](../README.md). The browser and development stacks share ports and run separately. Each integration suite creates a separate local database, bucket and Redis namespace. The migration check also exercised an existing local Phase 1 schema.

| Check | Observed result |
| --- | --- |
| `python -m tests.migrate` and container `alembic check` | Local 002 upgraded to 003. Fresh test databases also migrated through 001–003. No new upgrade operations detected. |
| `python -m pytest -q --tb=short` | **37 passed in 67.87 s**, including 12 distribution tests. |
| `python -m tests.cluster` | Two independent API processes shared a limit. Redis loss, hard worker termination, replacement, delayed retry and a concurrent pool completed successfully. Six jobs produced 12 distinct decodable outputs. A separate shutdown scenario drained two active slots and left a third job queued. |
| `npm.cmd --prefix frontend run build` | Vite production build succeeded with 117 modules. Bundling ignored two React Router module-level “use client” directives. |
| `python -m tests.browser` | Headless Chrome passed registration, logout, login, socket updates, queued cancellation, both processing pipelines, attempt display, API restart, session recovery, persisted results and the 390 px library layout. |
| `python -m tests.compose_smoke` | Development stack served the frontend and API. Jobs 4 and 5 passed with three image downloads and two PDF-derived downloads. |
| `python -m tests.compose_smoke --two-workers` | Jobs 6–9 passed. After upgrading pip and rebuilding only the Python images, jobs 10–13 passed again. Each batch produced ten checked downloads and one completed attempt per job across two worker IDs. |
| Ruff lint and formatting | `ruff check backend worker tests` passed. `ruff format --check backend worker tests` passed for 51 files. |
| Dependency checks | Full npm audit returned zero findings. Python runtime audit returned one open finding. See below. |

### Two-replica evidence

[The Docker test](../tests/compose_smoke.py) submits two WebP and two PDF requests with separate keys. It loads each downloaded image or preview and checks extracted text against the PDF fixture. Its query restricts the attempt table to those four job IDs and checks intersecting start and finish intervals for different workers.

```text
10 image.webp 3 outputs verified
11 sample.pdf 2 outputs verified
12 image.webp 3 outputs verified
13 sample.pdf 2 outputs verified
attempts|jobs|workers|completed|overlap 4|4|2|4|t
```

After Compose stopped both workers, a join of these attempts with worker registrations returned two OFFLINE workers with two attempts each. Both local stacks were stopped with volumes preserved.

## Original requirements checklist

All twelve sections below are implemented. Test names refer to [distribution tests](../tests/test_distribution.py), [process tests](../tests/cluster.py) and the [Phase 1 regression suite](../tests/test_phase_one.py). The [architecture](../docs/ARCHITECTURE.md) includes diagrams, state transitions, failure scenarios and the scheduling model.

| Requirement | Implementation and verification |
| --- | --- |
| 1. Distributed pool — pass | `worker/worker.py` registers independent UUIDs and drains on shutdown. `worker/heartbeat.py` maintains registration and active leases. Each process supports 1–8 slots, default 2. Compose caps each worker at 2 CPUs and 2 GiB. The Docker query proves concurrent execution. The cluster drain test verifies bounded intake. |
| 2. Atomic claims — pass | `backend/queue_service.py` uses ZPOPMAX. `worker/leases.py` conditionally acquires QUEUED in PostgreSQL, creating the attempt and lease in one transaction. Revision 003 enforces one unfinished attempt per job. Reconciliation repairs lost pops. Eight competing claims produced one winner. Redis command compatibility was reviewed against the public documentation linked in the architecture. Managed runtime verification is deferred. |
| 3. Idempotency and deduplication — pass | `backend/routers/jobs.py` scopes keys to an owner and compares normalized payloads. Key reuse returns the same job or 409 on conflict. Matching unkeyed active submissions coalesce. Redis projects one member per ID. Attempt-specific object paths, conditional finalization and a unique result type per new job output fence duplicates. See `test_duplicate_claim_and_fence` and `test_admission_and_unkeyed`. |
| 4. Priority and aging — pass | HIGH, NORMAL and LOW use 100, 50 and 20 points minus creation time multiplied by AGING_RATE. Earlier creation wins within a priority and earlier serial ID breaks score ties. `test_real_redis_fairness` uses real Redis with controlled arrival timestamps. LOW won at simulated second 80 amid continuous HIGH arrivals. Concurrent pops were distinct. |
| 5. Heartbeats and leases — pass | The 30 s default lease renews every third of the interval. SQL time, current token and status guard renewal, progress and finalization. `worker/recovery.py` detects expired attempts and stale registrations. The cluster test killed an active process tree, observed DEAD and verified recovery by a replacement with a shortened 4 s lease. A separate race test rejects late updates and old output prefixes. |
| 6. Automatic retries — pass | `worker/leases.py`, `worker/scheduler.py` and `backend/delivery.py` persist classifications, delay, deadline and attempt history. For failure n, equal jitter selects half to all of min(cap, base × 2^(n−1)). Defaults are 2 s base, 120 s cap and 3 total attempts. The delayed index and SQL deadline free slots for ready work. Backoff bounds, renewal, nonblocking delay, real retry timing and manual replay passed. |
| 7. Dead letters — pass | FAILED rows leave the runnable indexes. Owner-only failed filter, history, attempts and retry endpoints support inspection and replay in JobsPage and JobDetailPage. Replay checks capacity and live ownership and resets the budget while retaining history. Checksum failure terminated after one attempt. Missing input exhausted retries, then succeeded on manual replay after restoration. |
| 8. Transactional outbox and consistency — pass | `backend/migrations/versions/003_delivery.py` inserts events in the SQL transaction. `backend/delivery.py` locks batches of up to 32 with SKIP LOCKED, projects current state and tracks PENDING, failures, next availability and PUBLISHED. Publication failures back off up to 60 s. Reconciliation scans SQL and Redis. Rollback, six competing dispatchers, failed publication, cold Redis restart and index corruption were exercised. |
| 9. Backpressure and distributed limits — pass | `backend/limits.py` uses atomic Redis Lua counters per subject and serialized SQL admission counting queued, running and delayed work. Configurable defaults are 180 authenticated requests per minute, 20 active jobs per owner and 500 total. Overload tests verified 429, 503 and Retry-After. File, request, slot and child limits bound work. |
| 10. Processing and storage — pass | `backend/storage.py` reads bounded chunks. `backend/routers/files.py` deduplicates live files by owner, sanitized name and checksum. The worker uses memory buffers, killable children and up to two parallel independent small-image transforms. PDFs and larger images run sequentially. `worker/cleanup.py` sweeps expired staging, abandoned drafts, deleted originals and failed attempt prefixes. Cleanup tests checked deletion and owner isolation. Default failed-output retention is one day with a timeout safety margin. |
| 11. Caching — pass | Redis stores an owner-specific file count for 30 s by default. Mutations invalidate it. Cache outage falls back to SQL. Tests covered TTL, owner separation, invalidation and offline reads. Jobs, authorization, sessions and signed URLs bypass this cache. |
| 12. Security — pass with residual advisory | `backend/auth.py`, routers, middleware and `backend/websocket.py` enforce password hashing, expiring session-bound JWTs, rotating refresh digests, HTTP-only cookies, explicit origins and socket identity. Owner-scoped SQLAlchemy queries use bound values. Request sizes, operation parameters, MIME, signatures, checksums, dimensions and pages are validated. Staging and private UUID object paths separate writes from signed downloads. Tests cover invalid credentials, rotation, cross-user requests, socket rejection, invalid files, session headers and timeouts. See dependency review below. |

## Acceptance gates

| Passed gate | Observed evidence |
| --- | --- |
| Concurrent workers | Docker recorded overlapping intervals for two distinct worker IDs. |
| Exclusive claims and results | Eight contenders yielded one claim and one winning result set. |
| Duplicate submissions | Eight simultaneous keyed calls shared one ID. Mismatched reuse returned 409. Active unkeyed duplicates coalesced. |
| Starvation prevention | LOW competed successfully at the configured crossover under continuing HIGH submissions. FIFO ties passed. |
| Crash recovery | Hard termination during PROCESSING led to lease expiry, retry and completion by another worker. |
| Stale-worker fencing | Expired ownership could neither renew, report progress, fail nor finalize the job. |
| Retry timing | Jitter bounds and cap passed. Recovery respected the persisted eligibility time. |
| Permanent failure isolation | Invalid checksum reached FAILED directly. Exhausted transient work remained inspectable and replayable. |
| Committed work survives Redis outage | One acknowledged job lost its queue entry and a second durable event failed publication during the outage. Both recovered. |
| Queue repair | Missing, wrong-index, cancelled, malformed and unknown entries were reconciled. |
| Distributed rate limiting | Two API processes returned 200, 200, 200, 429 against one shared budget of three. |
| Backpressure | Reduced personal and global limits rejected excess work. Redis admission loss rejected protected writes while reads continued. |
| Cancellation races | Eight claim/cancel races produced mutually exclusive outcomes. |
| User isolation | File, job, result, attempt, cache, deduplication and socket checks kept accounts separate. |

## Phase 1 regression coverage

The [Phase 1 baseline](PHASE_1_ACCEPTANCE.md) remains covered by 25 tests in the combined suite and the browser workflow. Coverage includes authentication and revocation, schema constraints, direct staged and multipart upload, validation, ownership, signed downloads, deletion rules, scheduling, job history, progress, cancellation, processing deadlines and retry. The browser verified a 120 × 60 resize, compression, thumbnail, extracted text and first-page preview. The API restart preserved access and results. Transient failures now pass through RETRY_WAIT before terminal exhaustion.

## Dependency review

- The frontend moved from react-scripts to Vite 7.3.8 and updated Axios and React Router. The production build and browser checks passed. Full npm audit reported **zero** known vulnerabilities after the lockfile updates.
- PyJWT 2.15.1 replaced python-jose 3.5.0 following PYSEC-2026-4298. The installed-package audit also found advisories in the base image's pip 25.0.1. Both Dockerfiles now install pip 26.2. The rebuilt backend and worker reported identical inventories of 56 packages. Worker `pip check` reported no broken requirements.
- The final `uvx pip-audit --no-deps --disable-pip --progress-spinner off -r .venv/phase2-runtime.txt` used the complete installed inventory from `python -m pip list --format=freeze` in the backend container. It exited **1** for **Pillow 13.0.0, CVE-2026-137940**. The scanner listed no fixed version. The advisory concerns ImageMath arithmetic. FileFlow does not invoke ImageMath. API and worker image opens restrict formats to JPEG, PNG and WebP. Size and pixel bounds, processing deadlines and Linux child resource limits reduce exposure. These controls do not patch the library. Recheck the advisory and upgrade and rerun image, browser and Docker tests when a fix is available.
- The scans cover package advisories. They do not establish operating-system image security, provider permissions or resistance to every malformed input. Local debug cookies and emulator credentials are restricted to development. No secrets or signed links are included in this evidence.

## Guarantees and remaining limits

- Delivery is **at least once** with eventual service recovery, retained durable data and running coordinators. Processing may repeat. PostgreSQL controls which result set becomes visible. Object uploads and SQL commits are separate. Cleanup is asynchronous and must be enabled. Successful results, history and published events currently accumulate.
- Aging bounds overtaking by newer arrivals given consistent timestamps, finite older work and continuing worker progress. The simulated fairness run and small local concurrency runs establish behavior, with no throughput or latency guarantee.
- Admission serialization may limit write throughput. Redis resets can reset rate windows. A concurrent cache fill or failed invalidation can leave a stale count until expiry.
- Chunked reads still lead to full decoding in memory. Linux child limits supplement container bounds. Windows relies on deadlines and input limits. Direct PUT size is enforced at completion and temporary staging can exceed the declared size.
- Stop older workers before revision 003. Legacy results lack attempt metadata. The upgrade preserves them. Synthetic local data remains on retained volumes. Cloud DNS, credential verification, managed migration, provider quotas and deployment remain deferred. Phase 3 requires explicit approval.
