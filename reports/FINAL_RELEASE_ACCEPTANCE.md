# FileFlow release acceptance · 31 December 2026

**Production cutover complete.** [Vercel UI](https://fileflow-iota.vercel.app) and [Render API](https://fileflow-api-ldp8.onrender.com/health/ready) are live. The [operator dashboard](https://fileflow-api-ldp8.onrender.com/ops) requires a separate token. Processing runs on the operator's machine during scheduled sessions. **Workers are stopped.** New jobs wait for the next session.

## Release checklist

The [three-phase audit](FINAL_ACCEPTANCE.md), [rehearsal](MIGRATION_PLAN.md) and [cloud preflight](CLOUD_VERIFICATION.md) document the earlier tests. The following observations cover the release itself.

| Requirement | Result and evidence |
| --- | --- |
| Management and writer freeze | Passed. Verified both provider sessions and project identities. Disabled automatic releases, suspended the Render writer, checked database activity and worker heartbeats. Kept workers stopped through migration and API checks. |
| Backup and recovery | Passed. Fresh custom PostgreSQL dump after freeze, 22,205 bytes before Windows user-bound DPAPI encryption. Checked SHA-256 and restored twice into isolated PostgreSQL 18. Keep the encrypted archive and matching Windows profile private. No production rollback needed. |
| Preservation | Passed. Rechecked the locked database against the rehearsed snapshot and checked R2 input presence. Compared original fields and identifiers for 19 users, 43 files, 31 jobs, 31 results and 10 workers before commit. Only the 12 approved dispositions changed legacy fields. |
| Neon migration | Passed under exclusive locks in one transaction. Corrected 16 nullability differences, four FK cascades and priority and descending indexes. Applied 001 and 002, recorded failure dispositions, then applied 003. Metadata comparison passed before and after commit. |
| Legacy failures | Passed. IDs 7, 10, 13, 14, 17, 18, 23, 24, 29, 30, 35 and 36 retained with FAILED, INPUT_NOT_FOUND and completion/update timestamps. Verified 12 reason entries among 43 history rows. No missing objects were recreated. |
| Legacy queue | Passed. Exactly three pending outbox events for IDs 1, 6 and 9 and zero attempts at cutover. After readiness and configuration checks, a restricted worker completed all three on their first attempts. |
| Production configuration | Passed. Verified Render settings including the dedicated Upstash endpoint, Neon, private R2 and authentication. Vercel uses frontend, Node 22, Vite and the HTTPS API. Readiness returned 200. HTTPS, browser origin, session and WSS checks passed. |
| Repository safety | Passed. Exact credential checks for history and candidate files, Gitleaks and staged checks before publication. Private environments, operator credentials and backups excluded. |
| Local regression | Passed. 44 Python tests in 109 seconds plus a targeted worker notification failure regression, three Node tests, ESLint, Ruff checks on 60 files and 118-module Vite build. npm audit reported zero vulnerabilities. Python exception below. |
| GitHub Actions | Passed [release run](https://github.com/pullangari-vedaprakash/fileflow/actions/runs/52916181218) and [worker fix run](https://github.com/pullangari-vedaprakash/fileflow/actions/runs/52917247065). [Workflow](../.github/workflows/verify.yml) covers lint, builds, migration, pytest, browser, cluster, fault injection, two Compose workers and runtime audit. |
| Deployment revisions | Passed. Render live and Vercel production READY at 3b6ba25. Follow-up 0b3d09b changes only worker notification fallback and its regression test. The web components are identical. Later ignored Git builds can appear canceled on Vercel. Documentation-only publication skips CI. |
| Registration and sessions | Passed in Chrome and API probes. Registration, login, reload, refresh rotation, previous token rejection (401), logout and revocation passed. A different account received 404 for job, attempts and file download. |
| File processing and cancellation | Passed. Uploaded synthetic PNG and PDF through the API. Canceled job 37. Job 38 produced resize, compression and thumbnail results. Job 39 produced extracted text and preview. Retrieved all five through signed R2 URLs and checked image decoding and expected text. Direct browser R2 transfer was covered during preflight. |
| Scheduling and progress | Passed. Two independent local workers connected to managed services. SQL showed distinct worker IDs and overlapping attempts. HIGH PDF started before the earlier LOW image. WSS delivered intermediate progress including 10% and 50% for PDF and 5% and 30% for image. |
| Crash recovery | Passed. A test worker exited abruptly after claiming job 40. The expired lease produced a transient attempt and the replacement completed the job. Measured 83.47 seconds from crashed process return through replacement exit. Used a 60-second lease with 3-second test polling. Validated the resulting download. |
| Exhaustion and manual retry | Passed. Injected timeouts only in the test worker for job 41. Observed two transient outcomes and one exhausted attempt, then FAILED. API retry with normal execution completed and the output decoded. |
| Monitoring | Passed. Unauthenticated metrics returned 403. Authorized Prometheus output included latency buckets. Operator data returned 200 and Chrome displayed 21 live dashboard cards. |
| Restart and persistence | Passed. Render accepted restart with HTTP 200. A changed process start time and readiness 200 were observed after 76.12 seconds of polling. This is an observation interval, not measured downtime. Login, rotation, revocation and all five saved output checks passed again. |
| Shutdown | Passed. No running FileFlow containers or local worker or development server processes found. Workers exited OFFLINE except the intentionally crashed process recorded DEAD. Final SQL and Redis checks found zero pending events, active workers, ready jobs or delayed jobs. |

## Operating limits

Use the [PowerShell startup and shutdown procedure](../docs/DEPLOYMENT.md#running-a-demo). Start one worker per terminal, stop with Ctrl+C and verify drain. Coordinator and polling run with the worker. Automatic cleanup was disabled to protect existing data. Monitor retained files and synthetic fixtures. Render auto-deploy remains off and Vercel ignores automatic builds. Release future revisions explicitly. Revoke temporary management tokens when operational access is no longer needed.

Pillow 13.0.0 remains flagged by [CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9). No patched release was identified in the release review. FileFlow does not evaluate ImageMath expressions. JPEG, PNG and WebP decoder restrictions and resource bounds remain enforced. The scoped audit exception does not remove dependency risk. Recheck before upgrades and avoid adding expression evaluation. See [security controls](../docs/SECURITY.md).

Final observed database size via pg_database_size was 8,912,896 bytes. The database held 36 jobs (19 completed, 16 failed, one canceled) and 43 result records. Five new jobs were synthetic. No paid resources were provisioned. These counters measure application state. Billing totals cannot be inferred from them.

## Owner-supplied usage snapshot

| Service | Observed usage | Scope |
| --- | --- | --- |
| Neon Free | 0.16 CU-hours, 32.32 MB storage, 940.15 KB transfer | Project usage |
| Upstash Free | 34/500,000 commands, 4 KB/10 GB transfer, 0 B/250 MB stored, $0 | Dedicated database |
| R2 | 2.63 MB average storage, 12 Class A and 118 Class B operations | Single bucket for 24 hours. Confirm account totals for the billing month against [R2 Standard limits](https://developers.cloudflare.com/r2/pricing/). |
| Render Hobby | 0/750 instance hours, 0 MB/5 GB bandwidth, 0/500 pipeline minutes | Free web service, no card and $0 projected bill |
| Vercel Hobby | 125.54 MB/10 GB deployment storage, 10/1,000,000 CDN requests, 268.26 KB/100 GB transfer | No build-specific figures provided |

These are pre-release readings. R2 account-wide monthly totals and Vercel build-specific usage remain unverified. Vercel project management worked but the team endpoint returned 403. No post-release invoice or account-wide zero-cost guarantee is implied.

## Local benchmark boundaries

Eight users issued 1,000 authenticated empty job-list reads in 14.982 seconds. P50, P95 and P99 were 109.65, 179.09 and 245.26 ms. Equivalent eight-job PNG batches drained at 14.52, 23.93 and 26.60 jobs/min with one, two and four workers. Mean queue waits were 16.175, 8.801 and 6.090 seconds respectively. The ninth submission at capacity returned 503 each time. See [benchmark methodology](../docs/BENCHMARKS.md). Cloud checks were functional only.

## Verified resume evidence

- Built a distributed file processor with five transformations, transactional outbox delivery, Redis priority scheduling and fenced execution leases.
- Measured 66.74 requests/s with 179.09 ms P95 and zero errors across 1,000 authenticated local job-list reads from eight users.
- Increased measured throughput from 14.52 to 26.60 jobs/min across equivalent local one-worker and four-worker batches.
- Deployed a React frontend and FastAPI service on Vercel and Render, then verified recovery from an interrupted worker using Neon, Upstash and R2 with supervised local workers.
