# Local measurements · 30 December 2026

[Raw run](../reports/benchmark.json) · [Harness](../tests/benchmark.py) · [Recovery scenarios](TESTING.md)

One Windows 11 laptop, 16 logical CPUs, 15.7 GiB RAM, Python 3.12.2. Uvicorn and worker processes ran on the host. Docker Desktop provided PostgreSQL 17, Redis 7 and Moto on loopback. SQLAlchemy used the test profile's NullPool. Host workers used one slot each. These numbers describe a single local run with process startup and loopback costs.

## Authenticated reads

Eight registered users each issued 125 sequential GET /api/jobs/ requests concurrently across users against one API process. Accounts and files were prepared first. Job lists were empty. The measured interval excludes setup. The driver used HTTPX and a monotonic clock. Percentiles use the nearest rank.

| Requests | Seconds | Requests/s | P50 ms | P95 ms | P99 ms | Errors |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 14.982 | 66.74 | 109.65 | 179.09 | 245.26 | 0 |

## Equivalent queue drains

Each run submitted eight distinct keyed jobs together, one per user, before starting workers. Each used a 1024 × 768 solid PNG and requested resize and thumbnail. All eight were accepted in each batch. A ninth request at the configured capacity of eight returned 503 with Retry-After each time. It is excluded from latency and error counts. All 24 intended jobs completed with one attempt each. All three runs recorded two HIGH, three NORMAL and three LOW starts in that order.

| Workers | POST P50 / P95 / P99 ms | POST/s | Drain s | Jobs/min | Mean wait s | Mean attempt s | Efficiency |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 233.15 / 353.28 / 353.28 | 22.04 | 33.068 | 14.52 | 16.175 | 3.770 | 100% |
| 2 | 375.08 / 478.00 / 478.00 | 16.73 | 20.062 | 23.93 | 8.801 | 4.520 | 82.41% |
| 4 | 254.66 / 360.34 / 360.34 | 22.08 | 18.048 | 26.60 | 6.090 | 7.858 | 45.81% |

Drain starts just before launching workers and ends when SQL polling observes all eight completions, with 100 ms polling intervals. Throughput is 480 divided by drain seconds. Efficiency divides throughput by the single-worker rate times worker count. Wait uses job creation to first claim. Processing uses attempt start to finish. The eight POST samples describe preloading and cannot measure how workers affect API latency.

Four workers produced 1.83 times the one-worker throughput. Queue wait fell while individual attempts took longer. Two workers achieved about 90% of four-worker throughput using half as many processes. The run cannot isolate CPU contention, interpreter startup or storage costs. No steady-state capacity or production SLA follows from this sample.

## Pressure and faults

The cluster harness routed one account across two API processes with a three-request limit and observed 200, 200, 200, 429. Pytest independently exercised a two-job personal limit. The recovery run killed a worker with two outstanding jobs after a Redis outage. Both completed 10.754 s after the kill in the final run. See [acceptance](../reports/PHASE_3_ACCEPTANCE.md) for all timing boundaries.

Run `python -m tests.benchmark` with the test profile up and other heavy suites stopped. This replaces the local JSON snapshot. Preserve earlier measurements separately before comparing changes. Repeat with realistic file distributions, warm pools and longer intervals before sizing any shared environment.

