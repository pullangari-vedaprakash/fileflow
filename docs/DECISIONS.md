# Architecture decisions

## Phase 2

- Keep a single SQL authority. Enforce the outbox with a database trigger so API, worker, replay and recovery transitions share one rule. Dispatch an up-to-date projection instead of replaying old queue instructions.
- Use the attempt UUID as an equality fence under a row lock. This is sufficient for PostgreSQL commits. Object storage has no lease check, so separate namespaces isolate attempts and a cleanup pass reclaims abandoned outputs.
- Run maintenance alongside each worker. SKIP LOCKED coordinates dispatch and recovery. Reconciliation can duplicate Redis operations, which is acceptable for a bounded local pool. Revisit the polling interval and provider command budget before managed use.
- Reserve capacity with a transaction-level advisory lock and count durable active rows. This prioritizes a strict cap over peak admission throughput. Revisit if measured contention warrants counters.
- Represent dead letters as FAILED jobs with attempt history. Manual replay keeps the original ID and its receipts. Do not create a separate Redis-only DLQ.
- Retain React and the existing start/build commands. Vite replaces the legacy build chain following dependency audit results. PyJWT replaces python-jose. The upload and worker image decoders explicitly select JPEG, PNG and WebP.
- Cache only the per-user file count. Ownership checks and all job status queries still reach PostgreSQL.

## Phase 1 baseline, superseded where noted above

- Keep the existing React pages, FastAPI routers, SQLAlchemy relationships, priority algorithm, worker and processors. Use PostgreSQL as the durable record. Redis broadcasts can be missed.
- Use forward-only Alembic migrations. The baseline creates a fresh schema or adopts a legacy schema with matching table and column names. It rejects partial or unexpected sets. Check types, constraints and indexes separately before any managed migration. Backup and restore are operational requirements for a downgrade.
- Store only a digest of a random refresh cookie. Rotation deletes the old session and inserts its replacement in one transaction. Access JWTs are session-bound. Signing in again is required for legacy clients. Cross-site hosting may require same-site routing if the browser blocks third-party cookies.
- The UI uses multipart upload to work without storage CORS changes. Direct clients can PUT to staging. Server verification incurs a read and a second write. PUT URLs alone cannot enforce a staging storage quota. Apply staging expiry before enabling large public workloads.
- Reuse existing worker control flow and put the five transforms in a disposable process. Phase 2 replaced the original fixed delay with a durable jittered deadline. The Linux child has a 768 MiB allowance above its initial virtual mappings. Windows uses the deadline and input/output bounds. The subprocess shares application privileges and is not a security sandbox.
- Local tests use Moto and development uses S3Mock because the MinIO image pulls failed. Both use the existing MinIO SDK. Emulators do not prove R2 signature enforcement or cloud write permissions.
- Host port 58080 avoids a pre-existing service on 8000. Keep port 8000 internal to Docker. Use local workers for demonstrations and stop them when idle to conserve managed quotas. No managed worker hosting assumed.

## Phase 3

- Keep monitoring in FastAPI with one read-only SQL snapshot and a bounded process histogram. This avoids another persistent service. Dashboard refreshes scan history, so large installations should preaggregate. Prometheus can scrape independently. No time-series database is bundled.
- Separate operator authorization from application sessions. Operator access is off by default. A single bearer is practical for a local demo. A shared production team would need named roles, revocation and audit records.
- Derive job correlation from the durable job ID and link it to the request UUID in API logs. This keeps revision 003 unchanged. Searching a request across services requires the submission log.
- Start equal, finite workloads from a stopped worker pool. This measures startup-inclusive queue drains. Two workers captured most of the measured four-worker throughput. Re-evaluate with realistic files before increasing the default slot count.
- CI verifies artifacts without deploying. The Render blueprint declares only the API. Keep worker execution separate until an explicitly approved host and budget exist. The dependency gate rejects additional findings and any listed fix for the narrow Pillow exception.
