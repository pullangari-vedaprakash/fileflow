# FileFlow final release acceptance · 31 December 2026

**Blocked at preflight. Production release has not been accepted.** The owner authorized the release. Render and Vercel management authentication is pending. The supplied dashboard readings indicate headroom within the observed scopes. Do not treat the previous local rehearsal as the production migration.

| Release requirement | Evidence and status |
| --- | --- |
| Production freeze and fresh encrypted backup | Pending. No authenticated Render controls were available to stop writers or verify automatic restarts. The prior encrypted backup and checksum exist. A new backup is required after freeze. |
| Revalidate objects, apply schema and disposition, check constraints and recovery | Pending on production. [Rehearsal](MIGRATION_PLAN.md) restored 19 users, 43 files, 31 jobs, 31 results and 10 worker records. Twelve failures and three queued jobs were verified on the local copy only. Repeat all checks after the freeze. |
| Cloud credentials, quotas and billing | Earlier [service probes](CLOUD_VERIFICATION.md) passed. Dashboard readings are recorded below. Account-wide R2 usage, Vercel build availability and applicable GitHub Actions allowance remain to be checked before consuming those resources. |
| Production environment, HTTPS, CORS, sockets and sessions | Earlier direct R2 browser checks passed. Render and Vercel management access missing. Hosted secrets, new API revision and production sessions remain unverified. |
| Security, lint and build | Release rerun passed 44 Python tests in 109 s, three Node tests, ESLint, Ruff checks on 60 files and the 118-module cloud-mode Vite build. Exact credential checks passed for Git history and 141 candidates. Gitleaks found no leaks in the candidate set. npm audit returned zero. The prior Python runtime inventory still reports Pillow 13.0.0 CVE-2026-137940 with no listed fix. Keep the [decoder restrictions](../docs/SECURITY.md) and recheck the staged tree and fresh images before publication. |
| GitHub and hosted CI | Remote main matched the local base and GitHub Actions permissions returned enabled. Release changes remain uncommitted. No push or hosted run. Confirm connected deployment triggers before pushing. |
| Render, Vercel and worker rollout | Not run. Prior public endpoints were https://fileflow-api-ldp8.onrender.com and https://fileflow-iota.vercel.app. They are not evidence of this release. Independent workers run on the operator machine. |
| Cloud end-to-end tests | Pending registration, login, refresh, logout, authorization, isolation, image resize, compression, thumbnail, PDF text and preview, concurrent workers, priority, progress, downloads, retry, cancellation, crash recovery, monitoring and restart persistence. |
| Shutdown | All four isolated local test services stopped. Managed worker execution remains disabled. No production writes, deployments or additional cloud workloads initiated. |

## Owner-supplied usage snapshot

| Service | Observed usage | Scope |
| --- | --- | --- |
| Neon Free | 0.16 CU-hours, 32.32 MB storage, 940.15 KB transfer | Project usage |
| Upstash Free | 34/500,000 commands, 4 KB/10 GB transfer, 0 B/250 MB stored, $0 | Dedicated database |
| R2 | 2.63 MB average storage, 12 Class A and 118 Class B operations | Single bucket for 24 hours. Confirm account totals for the billing month against [R2 Standard limits](https://developers.cloudflare.com/r2/pricing/). |
| Render Hobby | 0/750 instance hours, 0 MB/5 GB bandwidth, 0/500 pipeline minutes | Free web service, no card and $0 projected bill |
| Vercel Hobby | 125.54 MB/10 GB deployment storage, 10/1,000,000 CDN requests, 268.26 KB/100 GB transfer | No build-specific figures provided |

Before suspending service, verify both management sessions and project identities. The first encrypted entries contained only Ctrl+V control characters and did not authenticate. The corrected tools/Set-ReleaseAccess.ps1 reads each requested token directly from the clipboard after Enter and requires a successful read-only provider response before saving. The invalid-input rejection and encrypted replacement path passed a synthetic test with mocked HTTP responses. Live authentication remains pending. Its encrypted file is ignored by Git. Revoke temporary access after release. The prior encrypted archive passed another decryption and digest check. A new backup must follow the actual writer freeze.

## Resume sequence

Authenticate management access privately and verify quota headroom. Confirm the correct projects and disable automatic deployments before pushing. Follow the [migration plan](MIGRATION_PLAN.md) including the freeze, fresh backup, rollback checks, exact job IDs and publication gate. Keep all workers stopped until migration and configuration pass.

After cutover checks, enable MANAGED_WORKER_ENABLED only in the approved worker process environment. Run python worker/worker.py from the repository root with one slot. Use a second supervised process only during the bounded concurrency check. Send SIGINT or SIGTERM, wait for in-flight work to drain, confirm OFFLINE and remove the process override. See [deployment runbook](../docs/DEPLOYMENT.md).

## Verified resume evidence

- Built a distributed file processor with five transformations, transactional outbox delivery, Redis priority scheduling and fenced execution leases.
- Measured 66.74 requests/s with 179.09 ms P95 and zero errors across 1,000 authenticated local job-list reads from eight users.
- Increased measured throughput from 14.52 to 26.60 jobs/min across equivalent local one-worker and four-worker batches.

[Benchmark definitions](../docs/BENCHMARKS.md) apply. No hosted performance or production release claim is supported.
