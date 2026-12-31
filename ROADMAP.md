# FileFlow delivery plan
## Phase 1 • local acceptance passed

See [acceptance evidence](reports/PHASE_1_ACCEPTANCE.md). See the latest cloud verification for DNS and legacy schema status. No deployment. Phase 1 approved.

### Implementation sequence
1. Audit code, tests, configuration and read-only connectivity. Establish isolated PostgreSQL, Redis and S3 services before running existing tests.
2. Freeze baseline schema, migrate additively, check fresh and existing installs. Replace startup DDL, enforce constraints, scope and paginate queries.
3. Issue short access tokens and rotating revocable sessions. Restrict origins and authenticate sockets without URL credentials.
4. Bound uploads and validate content. Verify direct uploads in staging, store immutable originals, checksums and metadata. Support deletion and signed downloads.
5. Validate operation options, bound processing time and memory. Exercise all five transformations and inspect downloaded bytes.
6. Enforce transitions, retry and cancellation rules. Record history. Resynchronize REST on socket reconnect and missed events.
7. Complete responsive files, upload, job and preview screens. Verify browser workflow, persistence and production build. Record results and stop for review.
## Phase 2 • implemented and verified locally

[Acceptance report](reports/PHASE_2_ACCEPTANCE.md) covers evidence, guarantees and residual risks. All cloud checks, credential work, managed migrations and deployment remain deferred until the three development phases finish. Phase 2 approved.

Local verification passed 37 backend tests, browser and process recovery scenarios, and a two-replica Docker run with four jobs and ten verified downloads. Track Pillow CVE-2026-137940 until a patched version is available.

### Delivered scope
- Define attempt and lease schema, fencing, worker registration, shutdown and configurable concurrency. Test simultaneous claims and stale commits.
- Commit job and outbox together. Add idempotency keys, duplicate-safe dispatch and reconciliation. Test Redis loss and replay.
- Verify aging fairness. Schedule exponential backoff, classify failures and add DLQ inspection and redrive. Exercise crashes and cancellation races.
- Add distributed limits, queue backpressure and safe cache invalidation where justified. Review dependencies, permissions and resource bounds. Record evidence and stop.

## Phase 3 · local verification

- [x] Request and execution logs, protected operational dashboard, Prometheus output, readiness and liveness.
- [x] Browser replay and reconnect, PostgreSQL and object faults, dispatcher and worker recovery, security and configuration tests.
- [x] Eight-user API and queue benchmarks, equal cold starts with 1/2/4 workers and explicit overload observations.
- [x] Local workflow checks, production builds, dependency review, architecture and interview material.
- [x] [Phase 3 evidence](reports/PHASE_3_ACCEPTANCE.md) and [final audit](reports/FINAL_ACCEPTANCE.md).

## Cloud verification after local approval

All three phases approved locally. [Cloud verification](reports/CLOUD_VERIFICATION.md) covers the Neon TLS fix, local legacy rehearsal, successful dedicated Redis and R2 browser checks, 12 missing legacy inputs and public host versions. Follow the [deployment gates](docs/DEPLOYMENT.md). Await explicit approval before any managed change, push, migration or release.
