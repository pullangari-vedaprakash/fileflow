# Deployment review and future checklist

**Deployment pending.** See [cloud verification](../reports/CLOUD_VERIFICATION.md) for read-only Neon checks, isolated R2 tests, DNS findings, host checks and limits. No deployment job is configured.

## Local topology

Use the [Compose commands](../README.md). API and worker run without root in separate images. PostgreSQL, Redis and S3Mock are local. The API applies local migrations before startup. Its readiness probe checks revision 003, a Redis ping and bucket existence. Worker availability has a separate metric. Stop workers first and allow at least the processing timeout plus cleanup time. Compose defaults to 105 seconds for workers.

## Before an approved deployment

- [ ] Inventory existing resources privately, agree a zero-cost scope and back up PostgreSQL and objects. Resolve Redis DNS and validate TLS, quotas and supported commands in an isolated target. Never paste provider secrets into tickets.
- [ ] Configure Neon DATABASE_URL with sslmode=require and a trusted certificate chain. The production engine passes a hostname-verifying TLS context using trusted system roots. The asyncpg adapter strips URL query parameters, including channel_binding. It does not enforce channel binding. Size the total connection pool for API and workers. Use a unique NAMESPACE and one shared database, Redis and bucket for each environment.
- [ ] Set REDIS_URL with rediss, MINIO_ENDPOINT as host without scheme, MINIO_SECURE=true, MINIO_BUCKET, MINIO_ACCESS_KEY and MINIO_SECRET_KEY for private R2 access. Verify bucket HEAD, staged PUT, GET, cleanup, signature expiry and exact browser origins. Keep staging lifecycle separate from successful results.
- [ ] Restore a backup into staging. Compare legacy columns and constraints with migrations. Stop old writers and workers. From backend with isolated, reviewed target settings run `alembic current`, `alembic upgrade head`, `alembic check`. Rehearse restoring the backup before touching real data. Do not roll old consumers onto revision 003.
- [ ] Review render.yaml for the API only. Set a distinct random JWT_SECRET of at least 32 bytes, DEBUG=false, exact comma-separated HTTPS CORS_ORIGINS and COOKIE_SAMESITE=none for cross-site refresh. Prefer same-site routing if cookies are blocked. Keep MONITOR_TOKEN unset unless private monitoring is needed. Verify the runtime and free plan at approval time.
- [ ] Use Vercel project root frontend, npm ci, npm run build, output build and the SPA rewrite in vercel.json. Set REACT_APP_API_URL to the HTTPS backend origin followed by /api before building. Vite exposes REACT_APP_ variables publicly. Never place secrets there. Check WSS, reload on nested routes and refresh after restart.
- [ ] After [migration approval and job checks](../reports/MIGRATION_PLAN.md), set MANAGED_WORKER_ENABLED=true only in the authorized worker process environment. Start `python worker/worker.py` independently on an approved user-controlled host using worker/requirements.txt and the same service settings. The shared settings validator also requires a valid JWT secret and HTTPS origins. Use a separate random worker-only secret as workers do not sign tokens. Set CLEANUP_ENABLED=true on at least one coordinator. Budget CPU, RAM, storage and Redis traffic. No paid or always-on hosted worker is assumed.
- [ ] Check readiness, worker heartbeats, outbox age, a synthetic five-operation workflow, cancellation, duplicate submission, DLQ and shutdown. Verify operator restrictions and disable access logs that capture URLs. Document rollback and get separate approval before any production switch or repository push.

Rollback means stopping new consumers and writes, preserving evidence, restoring the tested database and object snapshot where necessary, and rebuilding disposable queue indexes in the matching namespace. Account for writes after the snapshot before resuming service.

