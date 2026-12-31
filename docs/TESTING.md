# Verification runbook

Use the [README test profile](../README.md) from the repository root. Python 3.12, Node 22, Docker Compose and Chrome are required. Install tests/requirements.txt in a virtual environment and run npm ci in frontend. The scripts isolate configuration before importing application modules. Do not use a shared service on a test port.

| Command | Scope and assertions |
| --- | --- |
| `ruff check backend worker tests` and `ruff format --check backend worker tests` | Source quality. |
| `python -m tests.migrate` | Upgrade the persistent local test schema then compare metadata. New suites separately migrate a fresh database. |
| `python -m pytest -q` | Existing auth, validation, schema, file, job, worker and socket tests, 12 distribution cases plus monitoring, redaction, format, configuration and audit gates. |
| `npm --prefix frontend run lint`, `npm --prefix frontend test`, `npm --prefix frontend run build` | JSX lint, endpoint and secure socket tests, Vite production build. |
| `python -m tests.browser` | Real Chrome against the built SPA. Deletes only a synthetic input, verifies DLQ and manual replay, checks image and PDF downloads, authenticated reconnect, mobile layout and the operator UI. |
| `python -m tests.cluster` | Two APIs, dedicated Redis stop and cold restart, worker process-tree kill, lease expiry, replacement pool and bounded drain. Uses a four-second lease and 0.4 s retry base. |
| `python -m tests.faults` | Stops only the test PostgreSQL service. Checks liveness, unavailable reads and persistent data after restart. Recreates lost acknowledgement by resetting a test event to pending and launches independent dispatcher processes. |
| `python -m tests.benchmark` | Eight HTTP clients and equivalent 1/2/4-worker runs. See [method](BENCHMARKS.md). |
| `python -m tests.compose_smoke --two-workers` | Separate local development stack, real nginx, S3Mock, ten verified downloads and SQL overlap between replicas. |

Run suites serially. Browser and faults need port 58080 free. Cluster needs 58084 and 58085. Benchmark uses 58089. The test profile maps 55439, 56389, 56390 and 55009. The PostgreSQL outage affects every client on that test service. If interrupted, rerun the test profile up command before continuing. Stop preserves volumes. Randomized test databases, users and buckets accumulate.

## CI and supply chain

[Verification workflow](../.github/workflows/verify.yml) installs dependencies, checks source and builds, runs integration and fault tests, builds containers, checks migration drift, runs the two-worker smoke and scans installed packages. Chrome is expected on the Ubuntu runner. The benchmark stays manual to prevent noisy performance comparisons. No production secrets are needed.

Run `npm --prefix frontend audit` and install pip-audit in the local environment. Export the backend container inventory with `docker compose --env-file compose.local.env exec -T backend python -m pip list --format=freeze --disable-pip-version-check` to an ASCII file, then run `python -m tests.audit <inventory-file>`. The scanner fails on unreviewed or fixable findings. Review the [Pillow exception](SECURITY.md) on every run.

