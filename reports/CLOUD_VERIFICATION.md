# FileFlow cloud verification · 31 December 2026

> Historical preflight. See [release results](FINAL_RELEASE_ACCEPTANCE.md) for the completed cutover and current operating state.

**Managed service connectivity passed. Hold deployment for legacy data review and migration approval.** Both credential files were checked. The new dedicated Redis connection and updated R2 policy work. No production application was started, managed database changed, hosted settings edited, code pushed or deployment executed. No paid resource was added.

## Current verification

| Component | Result | Boundary |
| --- | --- | --- |
| Neon | Verified TLS and role access. Rechecked active job metadata read-only. | Still legacy schema. Revision 003 would publish unfinished work. |
| Upstash | New endpoint resolved. TLS with hostname and certificate verification, authenticated PING, queue, pipeline, Lua and Pub/Sub passed. The application client also passed PING. | Isolated random keys and channel only. No production queue consumption. |
| Cloudflare R2 | All 9 preflights returned 204. All three Chrome PUT, GET and HEAD sequences returned 200 and matched bytes. Deletion confirmed. | 12 legacy input keys missing. |
| Render and Vercel | Local production settings and manifest comparison passed. Cloud-mode Vite build embedded the intended API. | Public host evidence below dates to 30 December. No hosted account settings or redeployment changes. |

## Credentials and configuration

The root and backend .env files match. Both contained a Redis CLI command with a separate TLS flag. The connection was converted to a TLS URI preserving the supplied endpoint, port and credential. No credential was rotated. DATABASE_URL, MINIO_ENDPOINT, MINIO_BUCKET, MINIO_ACCESS_KEY, MINIO_SECRET_KEY, MINIO_SECURE and JWT_SECRET were retained. A distinct random operator secret was generated and stored privately in both ignored files. No known invalid application credential remains. Management tokens are unnecessary for this probe.

The hosted control planes were not configured by these edits. At approval time copy reviewed settings through each provider's secret UI. Do not commit or upload the full environment file. The frontend receives only REACT_APP_API_URL.

## Technical evidence

### Neon

A direct driver probe verified the certificate chain and server hostname with a system TLS context. The original application configuration then failed independently with an asyncpg InterfaceError requesting a separate root.crt. [database.py](../backend/database.py) now supplies that verified OS trust context to asyncpg. The production SQLAlchemy path connected successfully twice following the fix. [Transport regression](../tests/test_database.py) checks certificate enforcement and hostname matching. The adapter strips the Neon URL query, including channel_binding. Verified TLS does not demonstrate SCRAM channel binding. Review any mandatory provider policy before rollout.

Read-only checks showed schema USAGE and CREATE, ownership through the connected role, SELECT/INSERT/UPDATE/DELETE privileges on all five legacy tables, sequence USAGE on all four public sequences, job TRIGGER permission and PL/pgSQL USAGE. Row-level security was off on these tables. No write privileges were exercised. A less privileged runtime role is preferable after migration. The measured database size was below 500 MB. That is not a project-wide billing measurement.

All five primary keys and legacy column sets matched revision 001. No Alembic version, sessions, job_history, attempts, garbage or outbox tables were present. No existing transition or dispatch function name conflicts were found. The baseline adoption check only compares column names. **An unmodified upgrade alone would leave drift.**

| Legacy table | Currently nullable fields required by local models |
| --- | --- |
| users | created_at |
| workers | status, last_heartbeat, created_at |
| files | created_at, updated_at, deleted |
| jobs | priority, status, progress, retry_count, max_retries, created_at, updated_at |
| results | type, created_at |

All 16 columns had zero conflicting rows. No incompatible priority, progress or status rows were detected. Email and storage key uniqueness were present. The priority-only index ix_jobs_priority was missing. The four references from files to users, jobs to users and files, and results to jobs lack the expected ON DELETE CASCADE. The partial result index is created by 003. These observations are point-in-time checks.

### Upstash and queue compatibility

[The managed test](../tools/check_redis.py) succeeded against the new database. It verified DNS, authenticated TLS, PING, expiring cache SET/GET, nontransactional pipeline, ZADD, ZPOPMAX ordering, ZRANGEBYSCORE delayed selection, ZSCAN, ZREM, Lua EVAL with INCR/EXPIRE/TTL, SUBSCRIBE, PUBLISH and actual message receipt. DEL and EXISTS confirmed the probe keys were absent. The actual backend connection factory passed a separate PING. No namespace flush, migration of stale messages or inspection of unrelated keys occurred. The previous DNS failure applies to the retired endpoint only.

### R2 browser evidence

Chrome used a fresh isolated page at each actual origin with a locally intercepted empty document. Browser security remained enabled and the signed requests went directly to R2. This tests browser enforcement without executing scripts from the deployed app. A separate HTTP client issued explicit OPTIONS requests for every method, including Content-Type on PUT.

| Origin | OPTIONS PUT / GET / HEAD | Chrome PUT / GET / HEAD | Content and cleanup |
| --- | --- | --- | --- |
| https://fileflow-iota.vercel.app | 204 / 204 / 204 | 200 / 200 / 200 | Exact bytes, deleted and absent |
| http://localhost:3000 | 204 / 204 / 204 | 200 / 200 / 200 | Exact bytes, deleted and absent |
| http://localhost:5173 | 204 / 204 / 204 | 200 / 200 / 200 | Exact bytes, deleted and absent |

Every preflight echoed the exact origin. Three random objects were checked absent before use. The previous CORS blocker is resolved. This test bypassed the legacy hosted API. The upgraded completion endpoint still needs a staged end-to-end check after schema preparation. See [R2 CORS guidance](https://developers.cloudflare.com/r2/buckets/cors/).

### Outstanding jobs · read-only disposition

| State | Total | Source HEAD matches stored size | NoSuchKey |
| --- | ---: | ---: | ---: |
| QUEUED | 10 | 3 | 7 |
| PROCESSING | 5 | 0 | 5 |

All 15 have distinct source keys, supported operation names, matching file ownership, live file records, no result rows, no exhausted retry budgets and last updates over 24 hours old. No worker heartbeat was recorded in the preceding minute. This does not prove all writers are stopped. No original bytes were downloaded. A size match alone cannot establish integrity.

**Before enabling any new consumer**, review the 12 missing objects against backups, historical buckets and prior storage locations. Do not create substitutes. Restore verified originals only with approval or agree an audited terminal disposition with the owner. Validate the three surviving inputs and obtain replay approval separately. Keep the API, dispatcher and worker offline during the cutover until the pending rows are reviewed. Removing Redis members cannot prevent reconciliation from requeueing SQL jobs.

### Hosting and production environment

- Render initially timed out on two public requests with a 55-second read timeout. A subsequent login preflight allowed the existing Vercel origin with credentials. Health and OpenAPI returned 200 on retry. The public schema lacked readiness, refresh, attempts and metrics. The readiness path returned 404. A cold start is plausible but unproven.
- [render.yaml](../render.yaml) targets the free API service only, root backend, Python 3.12, pip requirements, Uvicorn on the platform port and readiness health path. Automatic deployment is disabled in the manifest. Confirm live repository linkage and deployment settings separately. Startup requires revision 003. Do not switch the legacy service to the new health route early.
- [vercel.json](../frontend/vercel.json) specifies npm run build, build output and SPA fallback. Set the Vercel project root to frontend and use Node 22. The public JavaScript bundle referenced the intended API. The new endpoint helper derives WSS from HTTPS. Current remote cookie, socket and authenticated end-to-end behavior were not exercised.

| Configuration | Local production profile and hosting action |
| --- | --- |
| API | DEBUG false, only the Vercel HTTPS origin in CORS_ORIGINS, COOKIE_SAMESITE none, HS256, 15-minute access and seven-day refresh. Local HTTP origins apply to R2 and isolated development, not the managed API. |
| Frontend | Public HTTPS API base configured in frontend/.env.cloud for Vite --mode cloud. Default builds remain local. Set the same variable in Vercel before approval to release. |
| Operators | MONITOR_TOKEN generated privately. Configure only on the approved API host. |
| Shared | Fresh fileflow_v3 namespace, 60 s lease, three attempts, retry base 2 s and cap 120 s, aging 1 point/s. Keep both sides aligned. |
| Limits | One worker slot, five outstanding jobs per user, 25 total, 120 user and 30 IP requests/minute, count TTL 30 s, 50 MiB maximum and 90 s processing timeout. |
| Maintenance | IDLE_POLL_SECONDS and COORDINATOR_SECONDS both 20, reconciliation every 120 s. Cleanup disabled pending retention review. One-day failed output retention when enabled. |

The Render blueprint now pins the matching namespace, lease and admission controls. The worker remains independent. Local profile defaults retain fast polling. The root settings must never be used to launch a worker before the migration gate.

## Free-tier fit and worker strategy

Published allowances below are planning limits. The actual plans and monthly usage are unknown. Check dashboards before enabling sustained traffic. If an account can incur overage charges, keep the workload local until caps and available headroom are confirmed.

| Provider | Published limit and practical implication |
| --- | --- |
| [Neon](https://neon.com/docs/introduction/plans) | Free 100 CU-hours, 1 GB storage and 5 GB public transfer per project, scale-to-zero after five idle minutes. Continuous polling at 0.25 CU for 30 days would use 180 CU-hours. |
| [Upstash](https://upstash.com/docs/redis/overall/billing) | Free 500,000 monthly commands, 250 MB data and 10 GB monthly bandwidth. Continuous polling exceeds the command budget. |
| [R2 Standard](https://developers.cloudflare.com/r2/pricing/) | 10 GB-month, 1 million Class A and 10 million Class B requests monthly. Retained originals and results grow. Usage above free allowances can be billed. |
| [Render](https://render.com/docs/free) | 750 shared free instance hours per workspace monthly. Idle web services spin down after 15 minutes. Do not depend on a free web service for continuous background processing. [Health checks](https://render.com/docs/health-checks) also drive database, Redis and bucket reads. |
| [Vercel Hobby](https://vercel.com/docs/plans/hobby) | 100 GB fast data transfer. Keep the frontend static and confirm eligibility for personal use. File bytes travel via the API or object storage. |

**Recommended zero-additional-hosting-cost model** — run a supervised, time-bounded worker session on the existing user-controlled machine. Use a dedicated runtime with the approved cloud service variables and no local test overrides. Do not start it during verification. Each worker already includes coordination, retry promotion, outbox dispatch and lease recovery. A separate hosted scheduler is unnecessary.

The production profile now uses interruptible 20 s idle waits in [worker.py](../worker/worker.py) and 20 s maintenance waits in [scheduler.py](../worker/scheduler.py). The consumer immediately seeks work after a completed job. Approximate idle traffic is 180 ordered pops + 180 delayed checks + 60 empty scans per hour, or 420 commands/hour versus the prior 22,080. At 20 minutes/day over 30 days that is about 4,200 worker commands before active traffic, retries, health probes and API activity. This is a model, not a measured provider bill. Idle pickup can take another 20 seconds and delayed retries can wait multiple cycles. Polling still prevents Neon auto-suspend. Use bounded sessions, not continuous operation.

Use a single slot for normal demos, a second process only for short concurrency demonstrations and a local process supervisor with bounded restart attempts. Confirm fresh registration, drain queued and delayed jobs, stop gracefully and verify OFFLINE. Keep the machine awake and connected while processing. When all workers stop, accepted jobs wait in SQL and deadlines are handled when a coordinator returns. Pause intake outside announced windows if prompt service is required. There is no verified always-on, zero-cost guarantee. For unlimited local demonstrations use isolated local Compose.

## Phase compatibility and rollout

43 Python tests passed in 60.93 s. Ruff lint and format passed for 58 files. Local Chrome verified sessions, cancellation, DLQ replay, all five operations, reconnect and the four-job operator view. ESLint, three frontend tests and a 118-module cloud-mode build passed. The generated bundle contained the intended API base. Test services stopped with volumes retained.

All three phases passed local regression checks. Individual managed services passed their probes. Hosted end-to-end testing awaits migration and deployment approval. Before traffic cutover verify the staged API, session refresh, WSS, one supervised worker, a synthetic job through completion and the operator dashboard. Stop on inconsistent counts and restore the reviewed snapshot if required.

## Migration plan · pending approval

1. Confirm provider headroom, working Redis and R2 controls. Inventory and pause legacy submitters and workers. Recount outstanding jobs. At verification there were **10 QUEUED and 5 PROCESSING**. Review ownership, input availability and any existing outputs before deciding whether each should resume. Do not silently discard or duplicate work.
2. Back up the database and object inventory and rehearse restoration privately. In Neon Console → Connect select the intended branch, database and role, disable pooling and use a direct TLS connection for migration. Preserve the runtime pooled connection. Do not expose URLs in shell history.
3. On a restored isolated copy, compare actual constraint names, defaults, types, indexes, nullability and existing data. Review the behavioral change from adding cascade deletes. Prepare a separately reviewed transactional preflight to restore the 16 required NOT NULL constraints, four cascading references and missing priority index. Stop on unexpected nulls or foreign-key violations.
4. Rehearsal evidence from [tests/legacy_rehearsal.py](../tests/legacy_rehearsal.py) used synthetic local data only. It recreated the observed drift, normalized the fixture and ran Alembic 001–003. No new upgrade operations were detected. All 15 jobs became QUEUED, 15 distinct jobs had pending publication and 20 history records existed. This fixture is not a production migration script or a backup restore.
5. After separate authorization and a maintenance window, apply reviewed preflight and migrations with writers stopped. Confirm revision 003, Alembic consistency, history, constraints, pending events and preserved result counts. Do not run old consumers. Roll back through the tested snapshot if needed.
6. Deploy only after explicit approval. Verify API readiness, one worker, queue reconciliation, authorized monitoring, isolated sample processing, WSS and cookie refresh before admitting users. Keep the old queue untouched until reviewed.

## Pillow and release gates

The [Pillow release index](https://pypi.org/project/pillow/) returned 13.0.0. The [reviewed advisory](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) lists no patched version for CVE-2026-137940. API and worker code avoid ImageMath, limit supported image decoders to JPEG, PNG and WebP and retain input bounds, child deadlines and Linux resource limits. Keep the narrow audit gate and replace the pin once a patch passes regression tests. Residual risk remains.

Hold deployment until backup restoration, missing-source disposition, managed migration approval, hosted configuration, quota headroom, worker scheduling and staged verification are resolved. No GitHub push, migration or deployment is authorized by this report.

