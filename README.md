# FileFlow

[Open FileFlow](https://fileflow-iota.vercel.app) · [API readiness](https://fileflow-api-ldp8.onrender.com/health/ready) · [Release evidence](reports/FINAL_RELEASE_ACCEPTANCE.md)

**Demo availability** — Vercel serves the UI and Render hosts the API. Jobs wait in the queue between supervised [worker sessions](docs/DEPLOYMENT.md#running-a-demo).

FileFlow processes JPG, PNG, WebP and PDF files in background workers. Submit a job, choose priority, follow live progress and download the generated results. PostgreSQL records ownership and job history, Redis schedules work and broadcasts progress, and S3-compatible storage holds file contents.

[Final local audit](reports/FINAL_ACCEPTANCE.md) · [Phase 3](reports/PHASE_3_ACCEPTANCE.md) · [Benchmarks](docs/BENCHMARKS.md) · [Phase 2 acceptance](reports/PHASE_2_ACCEPTANCE.md) · [Audit](reports/AUDIT.md) · [Phase 1 evidence](reports/PHASE_1_ACCEPTANCE.md) · [Architecture](docs/ARCHITECTURE.md) · [Decisions](docs/DECISIONS.md) · [Roadmap](ROADMAP.md)

## Run locally with Docker Desktop

From the repository root, use the explicit local environment file so Compose never interpolates the managed .env. No cloud credentials are required.

```powershell
docker compose --env-file compose.local.env up --build -d --wait
docker compose --env-file compose.local.env ps
```

Open [the app](http://localhost:3000) or [interactive API documentation](http://localhost:58080/docs). Register a throwaway local account with an eight-character or longer password. Try a PNG with all three operations, then a PDF with text and preview. Use synthetic inputs. The local S3 emulator and development keys are for loopback only.

```powershell
docker compose --env-file compose.local.env stop
```

Use the same up command to resume. Add `--scale worker=2` to run two replicas. Each defaults to two concurrent slots. Configure WORKER_CONCURRENCY and other local overrides in the shared local service environment in docker-compose.yml. Keep NAMESPACE, bucket and database consistent across replicas. Never share a namespace with another database. Stop Phase 1 workers before the revision 003 upgrade. The new scheduler uses fresh namespaced Redis keys and rebuilds them from SQL.

Development runs PostgreSQL 17, Redis 7, S3Mock, the API, one Python worker and nginx. Compose runs migrations before API startup. The storage client uses the internal endpoint for reads and writes and signs browser links against localhost port 55008. Keep local volumes and avoid mixing this project with older Compose databases.

## Test profile

Stop the development stack before the browser run because both use ports 3000 and 58080. The integration profile uses isolated loopback ports 55439, 56389, 56390 and 55009. It uses Moto for S3. tests/local.py and tests/sandbox.py force local settings, bypass .env loading and create a fresh database, bucket and Redis namespace per suite. The upgrade check uses the persistent local test database. Test accounts, jobs and objects are disposable and can accumulate between runs. Do not point these ports at other services.

Use Python 3.12, Node 22.14 or later, Chrome and Docker Compose. PowerShell commands assume a virtual environment named .venv. Create it with python -m venv .venv only if it does not exist.

```powershell
.venv/Scripts/python.exe -m pip install -r tests/requirements.txt
docker compose --env-file compose.local.env -p fileflow-tests -f compose.test.yaml up -d --wait
.venv/Scripts/python.exe -m tests.migrate
.venv/Scripts/python.exe -m pytest -q
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
.venv/Scripts/python.exe -m tests.browser
.venv/Scripts/python.exe -m tests.cluster
.venv/Scripts/python.exe -m tests.faults
docker compose --env-file compose.local.env -p fileflow-tests -f compose.test.yaml stop
```

The cluster harness needs local Docker access. It starts two APIs on 58084 and 58085, stops and starts the dedicated redis-fault service, kills a worker it created, and checks overlapping processing, recovery, rate limits and draining. It intentionally leaves one synthetic job pending in its private test database.

The browser harness starts and stops a static server, API and worker. It tests both pipelines, WebSocket progress, downloads and an API restart. For a separate smoke test with the development stack running, use `python -m tests.compose_smoke` in the activated environment. This creates synthetic data in the development profile.

To verify concurrent work across two Docker replicas, run the following from the repository root with the browser harness stopped and test dependencies installed.

```powershell
docker compose --env-file compose.local.env up --build -d --wait --scale worker=2
.venv/Scripts/python.exe -m tests.compose_smoke --two-workers
docker compose --env-file compose.local.env stop
```

The batch submits four jobs, validates ten downloads and queries local PostgreSQL through Compose. It requires four completed attempts and overlapping execution on two distinct worker IDs. Synthetic records and local volumes survive stop.

## Managed configuration

Use isolated services for development. Coordinate production changes with the owner.

Preserve existing files. Process variables override the root .env, which overrides backend/.env. See [.env.example](.env.example) for names. Never paste secrets into logs, tickets or frontend variables. The optional `python backend/check_services.py` probe performs schema introspection, Redis TLS PING, a bucket existence check and public HTTP checks. It never starts a worker or runs migrations.

Before any managed upgrade, back up the database, compare schema and indexes, review all migration revisions and test a restored copy. Stop old writers. From backend, `alembic upgrade head` applies migrations to the configured database and `alembic check` compares mapped metadata. Use an approved maintenance window. Existing schemas with different columns require manual review. Startup expects revision 003. There is no destructive downgrade.

For an approved deployment, install backend/requirements.txt, set DEBUG=false, supply a private JWT_SECRET, set MINIO_SECURE=true, use rediss and allow only the exact frontend origin in CORS_ORIGINS. For separate HTTPS sites evaluate COOKIE_SAMESITE=none and browser third-party cookie restrictions. Build React with REACT_APP_API_URL pointing at the public HTTPS API ending in /api. React derives the secure socket URL. The Render blueprint defines the API only. Workers run separately.

Once the managed environment is ready, run the API with `uvicorn main:app --no-access-log --port 58080` from backend. A worker can run independently from the root with `python worker/worker.py` after installing worker/requirements.txt. This consumes the configured queue. Only start it intentionally, keep the machine awake and stop it after pending jobs finish. Continuous polling consumes Redis commands. The release used local workers connected to managed services.

## API guide

Use the /api prefix. The older unprefixed REST paths remain available.

| Resource | Calls |
|---|---|
| Session | POST auth/register, auth/login, auth/refresh and auth/logout. GET auth/me |
| Files | POST files/upload with multipart file. GET files/ with q, offset and limit. GET files/count, files/{id} or files/{id}/download. DELETE files/{id} |
| Direct upload | POST files/presign with name and size, PUT bytes to the returned URL, POST files/complete/{upload_id} with name and size. Only completed uploads produce file IDs |
| Jobs | POST jobs/. GET jobs/ with state, limit and offset. GET jobs/{id}, jobs/{id}/history, jobs/{id}/attempts or jobs/{id}/results. POST jobs/{id}/retry or jobs/{id}/cancel |
| Results | GET results/{id}/download for a fresh one-hour link |
| Progress | Connect to /ws/{user_id} and send the access JWT as the first text frame within five seconds |

Login and registration accept JSON email and password. Use the access token as a Bearer credential. Refresh and logout use the HTTP-only cookie. Session rotation invalidates the previous access token. A missing or inaccessible object returns 404. Invalid operations return 400, model validation errors return 422 and deleting an active input returns 409.

Send an Idempotency-Key header on POST /api/jobs/ and reuse it for retries of the same logical request. Keys are scoped to one owner. Conflicting inputs return 409. The Failed (DLQ) filter opens terminal jobs for history and manual retry. Look at Retry-After on 429 or 503 responses. See [architecture](docs/ARCHITECTURE.md) for retry budgets, cleanup and consistency.

Example job body for an owned image

```json
{"file_id":42,"operations":["resize","compress","thumbnail"],"priority":"NORMAL","parameters":{"width":800,"height":600,"quality":45,"thumbnail":200}}
```

Choose LOW, NORMAL or HIGH. Resize fits the original aspect ratio within 1–4096 px on each axis. Thumbnail edge accepts 16–1024 px. JPEG quality accepts 10–95. PDF jobs accept extract_text and generate_preview with scale 0.5–3. The upload limit is 50 MiB. Still images are capped at 25 million pixels and unencrypted PDFs at 500 pages.

The [architecture notes](docs/ARCHITECTURE.md) describe priority aging, ownership, cleanup and failure windows. The [original diagram](architecture/architecture.md) is retained for context.

## Operations

The API serves [liveness](http://localhost:58080/health/live), [readiness](http://localhost:58080/health/ready) and an [operator dashboard](http://localhost:58080/ops). Before bringing up the local stack, set MONITOR_TOKEN in the current shell to a separate randomly generated secret with at least 32 printable ASCII characters. Use a password manager. Keep the value out of files, command history and frontend builds. Recreate the backend after changing it. Without this setting the dashboard has no data access.

Enter that token in the dashboard. Counts refresh every five seconds. For Prometheus, configure the API as a scrape target on /metrics and supply the token through a bearer credentials file. The API histogram covers one process. SQL gauges are global and should be read from one replica or deduplicated. Check the operator panel for active workers even when readiness passes.

## Engineering guide

[High-level design](docs/HLD.md) · [Low-level design](docs/LLD.md) · [Database](docs/DATABASE.md) · [API](docs/API.md) · [Security](docs/SECURITY.md) · [Testing](docs/TESTING.md) · [Deployment checklist](docs/DEPLOYMENT.md) · [Interview guide and resume](docs/INTERVIEW_GUIDE.md)

Run `python -m tests.benchmark` separately on the isolated test profile for the eight-user experiment. It updates reports/benchmark.json. The faults suite interrupts the local test database. Run it alone. Benchmark results are local. See the release report for hosted checks.
