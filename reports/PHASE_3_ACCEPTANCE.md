# Phase 3 acceptance · 30 December 2026

**Local development and verification passed.** No GitHub push, hosted workflow execution, cloud credential check, managed migration or deployment occurred. One unpatched dependency finding remains. See the [all-phase audit](FINAL_ACCEPTANCE.md) and [deployment gates](../docs/DEPLOYMENT.md).

## Implementation and verification

| Requirement | Implementation | Observed evidence and limits |
| --- | --- | --- |
| Structured logs | backend/telemetry.py, main.py, routers/jobs.py and worker/worker.py, recovery.py, scheduler.py | Request and correlation IDs, route, response class, duration, job linkage, attempt, worker and outcome. Redaction test excluded a synthetic secret from request headers, body and query. External proxy logs require separate review. |
| Prometheus and resource reporting | backend/telemetry.py, GET /metrics | Parsed histogram buckets and snapshot metrics. ProcessCollector supplies process resource metrics on supported Linux hosts. No historical time-series service bundled. |
| Latency, volume and errors | Response-header histogram by HTTP class, request count, mean and 5xx ratio | Process-local including probes. Client-side latency is measured separately in the benchmark. |
| Queue and worker monitoring | One SQL statement for counts by status, first-claim wait, finished-attempt mean, completions over 60 seconds, terminal ratios, retries, failed attempts, expirations, pending events and live workers | Counts reflect database state. A recovery counts closure of an expired attempt even if the budget is exhausted. Redis membership can temporarily differ. |
| Health | /health/live and /health/ready | During actual PostgreSQL downtime the process returned 200 for live and 503 for ready. Readiness checks revision 003, Redis and bucket existence. Docker waited for readiness. |
| Access-controlled operational UI | backend/ops.html, /ops/data and /metrics | Unauthenticated and regular JWT requests rejected. Chrome displayed the four jobs created by its own isolated suite and cleared the panel on disconnect. The shell contains no data. A separate operator secret enables access. |
| Automated coverage | tests/test_operations.py, test_distribution.py, existing regression modules and tests/browser.py | 42 pytest cases, 3 Node cases and real Chrome passed. Tests exercise scheduled retries, permissions, two users, all five transforms, replay, cancellation, reconnect and API restart. |
| Resilience | tests/cluster.py, faults.py and browser.py | All nine requested fault classes exercised below. No production service participated. |
| Controlled load | tests/benchmark.py and reports/benchmark.json | 1,000 authenticated reads, eight concurrent users and equal 1/2/4-worker workloads. Short local experiments only. |
| CI and production checks | .github/workflows/verify.yml, render.yaml, frontend/vercel.json, Dockerfiles and Compose | Local actionlint and component checks passed. Synthetic settings verify TLS requirements and hosted URL derivation. Hosted CI and provider behavior remain unverified. |
| Documentation | README, AGENTS, ROADMAP and docs | [Design](../docs/HLD.md), [algorithms](../docs/LLD.md), [architecture](../docs/ARCHITECTURE.md), [database](../docs/DATABASE.md), [contracts](../docs/API.md), [decisions](../docs/DECISIONS.md), [security](../docs/SECURITY.md), [testing](../docs/TESTING.md), [deployment](../docs/DEPLOYMENT.md), [measurements](../docs/BENCHMARKS.md) and [interview material](../docs/INTERVIEW_GUIDE.md). |

## Failure injection results

Durations are wall intervals measured by the harness's monotonic clock. Polling and startup are included. Several rows describe overlapping portions of one scenario. Do not sum them.

| Controlled fault | Actual behavior | Measured interval |
| --- | --- | --- |
| Redis unavailable | Dedicated nonpersistent Redis lost a published job's queue entry. A second SQL job committed while dispatch was offline. Pending failure was recorded and the queue was repaired. | Stop command to ping 1.472 s. Stop to both jobs complete including the subsequent worker kill 15.531 s. |
| Worker terminated during processing | Killed the process tree after a claim. Replacement honored the four-second test lease and stored retry deadline. Prior registration became DEAD. | Kill initiation to both outstanding jobs complete 10.754 s. Coordinator launch to initial claim 3.302 s. |
| PostgreSQL unavailable | Stopped the isolated database with a committed job. Readiness and authenticated job list returned 503. Liveness remained 200. Same API subsequently returned the queued job. | Stop initiation to persisted read 7.137 s. Start command to read 1.071 s. |
| Dispatcher restarted | Removed the local ready index and replayed pending publication using fresh processes running the real dispatch function. | First launch through acknowledgement 5.018 s. Second launch through acknowledgement 4.259 s. |
| Duplicate publication | Recreated the publish-before-ack window by restoring PENDING with the queue member present. One member, one completed attempt and one result remained. | Second launch through completed result 10.154 s. |
| Object request failure | Removed a synthetic PNG before worker startup. Reads of that key failed. After exhaustion the test restored the exact bytes and clicked Retry job. | Replay click to three download links 5.493 s. This tested missing-object responses, not an entire storage network outage. |
| Repeated failure | The missing object consumed the transient budget, then exposed manual retry. Regression tests independently assert two RETRY_WAIT entries and terminal failure. | Worker launch to visible DLQ action 19.756 s. |
| API restart | Stopped and restarted the API while the browser displayed completed results. The server returned its service response, and reloading recovered the session and results. | Stop initiation to responsive API 5.071 s. |
| WebSocket disconnection | Restart interrupted a live socket. Chrome received an additional authenticated ready frame before a page reload. | Same stop initiation to reconnected frame 6.111 s. |

The two-process cluster also returned 200, 200, 200, 429 for one shared three-request budget. Its six jobs yielded 12 distinct decoded outputs. During graceful drain two active slots finished, a third job stayed queued and the registration became OFFLINE.

## Benchmark highlights

| Measurement | Result |
| --- | --- |
| 8 clients × 125 authenticated empty job lists | 66.74 requests/s over 14.982 s, 0 errors |
| P50 / P95 / P99 | 109.65 / 179.09 / 245.26 ms |
| 1 / 2 / 4 workers, one slot each | 14.52 / 23.93 / 26.60 jobs/min |
| Mean queue wait | 16.175 / 8.801 / 6.090 s |
| Mean processing | 3.770 / 4.520 / 7.858 s |
| Efficiency | 100 / 82.41 / 45.81 percent |

All 24 intended submissions completed. Three additional requests at capacity returned 503 as expected. See [methodology](../docs/BENCHMARKS.md) for POST percentiles, host, workload and interpretation.

## Release checks

- `python -m pytest -q --tb=short` passed **42 tests in 60.90 s**. Ruff lint and format checks passed for 56 files. Migration comparison returned no new operations in both the test and development profiles.
- ESLint, three Node endpoint tests, Vite build of 118 modules, Chrome and npm audit passed. npm reported zero findings. Vite ignored two React Router module directives. ESLint 9 emitted an end-of-support warning during installation. Plan a compatible tooling upgrade.
- Actionlint 1.7.9 returned zero on the workflow. Local jobs ran on Windows with Linux containers. There is no hosted Ubuntu run or production release claim.
- Built backend, frontend and worker images. Local two-replica smoke jobs 14 and 16 each returned three valid WebP-derived outputs. Jobs 15 and 17 each returned expected PDF text and a decodable preview. SQL returned **4 attempts, 4 jobs, 2 workers, 4 completed, overlap true**. On stop both workers registered OFFLINE with two jobs each.
- Both Python images reported matching 57-package inventories. pip check found no broken dependencies. pip-audit reported **Pillow 13.0.0 CVE-2026-137940** with no listed fix. tests.audit reported a warning under a narrow exception. The raw scanner is not clean. No ImageMath use was found. The disguised TIFF regression and image allowlist checks passed. See [security review](../docs/SECURITY.md).
- Startup and operational checks are local. No external telemetry service, paid worker or new managed resource was introduced. Preserve local volumes. Cloud and GitHub actions require separate authorization.

