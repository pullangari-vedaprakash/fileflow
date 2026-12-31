# Deployment and worker operations

[Release results](../reports/FINAL_RELEASE_ACCEPTANCE.md) cover the production migration and deployment. Render auto-deploy is off and Vercel's ignored build command is `exit 0`. Pushes alone do not release code. For future approved releases, verify CI for the chosen SHA, deploy explicitly and verify the active production revisions. Review the ignore command before enabling Git deployments.

## Running a demo

From the configured Windows checkout, check the [operator dashboard](https://fileflow-api-ldp8.onrender.com/ops) with the private operator token. Review pending work and provider quotas first. This worker can claim **any** eligible job in the production namespace. Open a fresh PowerShell terminal in the repository root with the worker dependencies installed.

```powershell
try {
    $env:MANAGED_WORKER_ENABLED = 'true'
    .\.venv\Scripts\python.exe worker/worker.py
} finally {
    Remove-Item Env:MANAGED_WORKER_ENABLED -ErrorAction SilentlyContinue
}
```

Use one slot and a second terminal only for a supervised concurrency demo. The coordinator runs inside the worker. Keep the host awake. Allow 20 seconds for idle polling. Press Ctrl+C once in each terminal and wait for work to drain and the process to exit. Confirm zero active workers, pending events and unfinished jobs before closing the dashboard. Keep the managed flag disabled in both environment files. Redis polling and recovery pause between sessions. Automatic storage deletion was disabled for cutover. Review retention and bucket usage separately before enabling it.

## Local topology

Use the [Compose commands](../README.md). API and worker run without root in separate images. PostgreSQL, Redis and S3Mock are local. The API applies local migrations before startup. Its readiness probe checks revision 003, a Redis ping and bucket existence. Worker availability has a separate metric. Stop workers first and allow at least the processing timeout plus cleanup time. Compose defaults to 105 seconds for workers.

## Before an approved deployment

- [ ] Inventory existing resources privately, agree a zero-cost scope and back up PostgreSQL and objects. Resolve Redis DNS and validate TLS, quotas and supported commands in an isolated target. Never paste provider secrets into tickets.
- [ ] Configure Neon DATABASE_URL with sslmode=require and a trusted certificate chain. The production engine passes a hostname-verifying TLS context using trusted system roots. The asyncpg adapter strips URL query parameters, including channel_binding. It does not enforce channel binding. Size the total connection pool for API and workers. Use a unique NAMESPACE and one shared database, Redis and bucket for each environment.
- [ ] Set REDIS_URL with rediss, MINIO_ENDPOINT as host without scheme, MINIO_SECURE=true, MINIO_BUCKET, MINIO_ACCESS_KEY and MINIO_SECRET_KEY for private R2 access. Verify bucket HEAD, staged PUT, GET, cleanup, signature expiry and exact browser origins. Keep staging lifecycle separate from successful results.
- [ ] Restore a backup into staging. Compare legacy columns and constraints with migrations. Stop old writers and workers. From backend with isolated, reviewed target settings run `alembic current`, `alembic upgrade head`, `alembic check`. Rehearse restoring the backup before touching real data. Do not roll old consumers onto revision 003.
- [ ] Review render.yaml for the API only. Set a distinct random JWT_SECRET of at least 32 bytes, DEBUG=false, exact comma-separated HTTPS CORS_ORIGINS and COOKIE_SAMESITE=none for cross-site refresh. Prefer same-site routing if cookies are blocked. Keep MONITOR_TOKEN unset unless private monitoring is needed. Verify the runtime and free plan at approval time.
- [ ] Use Vercel project root frontend, npm ci, npm run build, output build and the SPA rewrite in vercel.json. Set REACT_APP_API_URL to the HTTPS backend origin followed by /api before building. Vite exposes REACT_APP_ variables publicly. Never place secrets there. Check WSS, reload on nested routes and refresh after restart.
- [ ] After [migration approval and job checks](../reports/MIGRATION_PLAN.md), set MANAGED_WORKER_ENABLED=true only in the authorized worker process environment. Start `python worker/worker.py` independently on an approved user-controlled host using worker/requirements.txt and the same service settings. The shared settings validator also requires a valid JWT secret and HTTPS origins. Use a separate random worker-only secret as workers do not sign tokens. Enable cleanup only under an agreed retention policy. Budget CPU, RAM, storage and Redis traffic. No paid or always-on hosted worker is assumed.
- [ ] Check readiness, worker heartbeats, outbox age, a synthetic five-operation workflow, cancellation, duplicate submission, DLQ and shutdown. Verify operator restrictions and disable access logs that capture URLs. Document rollback and get separate approval before any production switch or repository push.

Rollback means stopping new consumers and writes, preserving evidence, restoring the tested database and object snapshot where necessary, and rebuilding disposable queue indexes in the matching namespace. Account for writes after the snapshot before resuming service.

