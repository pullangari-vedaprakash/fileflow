# Phase 1 acceptance · 30 December 2026

**Local acceptance passed. Managed deployment remains unverified.** No Phase 2 work started. See [baseline](AUDIT.md), [setup](../README.md), [implementation](../docs/ARCHITECTURE.md) and [remaining work](../ROADMAP.md).

## Reproduction and evidence

Windows, Python 3.12, Node 22, headless Chrome, Docker Desktop. Tests used local PostgreSQL 17, Redis 7 and Moto. The six-service Docker development stack used S3Mock with the same MinIO client. Tests used synthetic accounts and files. Service checks below were read-only.

| Acceptance criterion | Outcome | Evidence |
|---|---|---|
| Registration and login | Pass | tests/test_auth.py and tests/browser.py registered, signed out and signed in. Session tests verified refresh rotation, reuse rejection and access revocation. |
| Image end to end | Pass | Chrome job 41 uploaded PNG, requested resize, thumbnail and compression. Three links returned decodable images. A 640 × 320 source resized to 120 × 60. JPEG passed in pytest. WebP passed via Docker. |
| PDF end to end | Pass | Chrome job 43 extracted the expected sample text and returned a decodable page-one PNG. Docker processed the same two operations. |
| Job transitions | Pass | tests/test_jobs.py and tests/test_phase_one.py verify rejection of invalid actions, durable history, attempts, completion and terminal failure. The database trigger enforces updates. |
| WebSocket frontend | Pass | Chrome observed authenticated ready, intermediate PROCESSING and COMPLETED frames on both jobs. tests/test_websocket_auth.py verified mismatched paths and actual two-user delivery. |
| Downloads and previews | Pass locally | All five browser workflow URLs returned HTTP 200 and expected contents. S3Mock returned all five outputs via the host endpoint. Real R2 URL enforcement remains unverified. |
| Retry and cancellation | Pass | Browser cancelled queued work. Removing a test-only original produced two waits then failure. Restoring it and retrying produced completion with preserved history. |
| Restart persistence | Pass | tests/browser.py stopped and relaunched the API, reloaded the detail route, recovered the session, results and live connection, then checked a 390 px library layout. Storage and database remained running. |
| Unauthorized access | Pass | Tests rejected unauthenticated and cross-user requests for files, staged uploads, jobs, history and results, plus unexpected refresh origins. |
| Migrations | Pass locally | tests.migrate adopted the legacy test schema and upgraded it. Compose ran the baseline and revision 002 on a fresh database. Both Alembic checks reported no new upgrade operations. |
| React production build | Pass | npm run build compiled successfully. Docker also built with npm ci and served a nested route via nginx. |
| Automated tests | Pass | Final python -m pytest -q --tb=short run passed 25 tests in 45.92 seconds. Browser and Compose smoke scripts passed separately. Includes corrupt files, direct PUT verification, checksum, deletion and process timeout. |
| Credential and resource preservation | Pass with diagnostic caveat | Neither .env was changed. Both are ignored. An exact-value scan found no configured secrets in tracked or candidate files. No cloud migrations, object writes, queue writes, plan changes, push or deploy. Initial Compose interpolation warnings displayed possible fragments of a local value. Subsequent commands explicitly used compose.local.env. |

Ruff formatting passed for 43 Python files and the E9, F and I rule groups passed. The broader default lint run flagged additional style, annotation and exception-handling rules. Full lint compliance is outstanding. Git diff whitespace check passed. Local containers were stopped and volumes retained.

## Managed services

| Check | Observation |
|---|---|
| Neon | Read-only introspection succeeded. Five baseline tables had the mapped column names. Sessions, history, checksum and parameters require a reviewed upgrade. |
| Upstash | Configured rediss URL present. DNS resolution failed with gaierror 11001 before TLS or authentication. Verify the instance and current endpoint privately before a cloud run. |
| R2 | Bucket HEAD succeeded. Upload, download and storage lifecycle settings were deliberately left untouched. |
| Public URLs | Vercel root and Render health returned HTTP 200. Render initially timed out. Responses do not establish deployed feature parity. |

## Limits and handoff

- Managed end-to-end testing needs working Redis DNS, an isolated cloud environment and a reviewed schema upgrade. No credentials should be posted in chat. No always-on hosted worker is assumed.
- Use the managed bucket's staging-only expiry policy for abandoned direct PUTs. The upload size is enforced at completion. A signed PUT may still create an oversized staging object. Storage and database commits are separate. Partial attempt outputs can remain after termination.
- A manual retry receives three new processing attempts. Automatic retry uses a fixed in-process wait. Crashes in publication, claim or retry windows can strand jobs. Worker recovery is not fenced. Do not claim guaranteed delivery or exactly-once execution.
- Phase 2 requires explicit approval. Concurrency, outbox, durable retries, dead letters, backpressure and distributed limits remain planned. No benchmark or production-readiness claim is supported by these tests.
