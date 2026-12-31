# Low-level design

## From a POST to a claim

1. FastAPI middleware generates a request UUID, accepts a valid correlation UUID and logs only a route name, timing, response class and internal identifiers. The authentication dependency validates session and subject and charges the shared Redis budget.
2. `routers/jobs.py` sorts operation names in the normalized payload and hashes it. Inside the SQL admission lock it checks owner and key, or the active unkeyed fingerprint. It locks the owned live file, validates operations and counts QUEUED, PROCESSING and RETRY_WAIT before insertion.
3. Triggers record history and a pending publication. After commit, an immediate dispatch is best effort. The worker coordinator repeats pending dispatch independently. SKIP LOCKED permits multiple dispatchers. Replaying a delayed event reads the job's current state.
4. A ready score is priority weight minus AGING_RATE times UTC creation seconds. Adding the same current-time term to every score would leave ordering unchanged. At 1 point/s a LOW job ties a fresh HIGH after 80 seconds. Equal scores use inverted zero-padded serial IDs so ZPOPMAX selects the earlier ID. Popping and acquiring an execution lease are distinct steps.
5. `leases.claim` updates only QUEUED, assigns a UUID and deadline, and inserts one unfinished attempt. A stale queue member yields no claim. The heartbeat renews current unexpired tokens every lease/3.

## Failure and handoff

```mermaid
sequenceDiagram
  participant A as Worker A
  participant D as PostgreSQL
  participant B as Worker B
  participant R as Redis
  participant S as Storage
  A->>D: Conditional claim with token A
  A->>S: Write attempt A objects
  Note over A,D: Heartbeat stops and lease expires
  B->>D: Lock expired job and close attempt
  B->>R: Project delayed deadline
  B->>D: Confirm deadline and requeue
  B->>R: Publish then pop
  B->>D: Claim with token B
  A->>D: Late finish with A rejected
  B->>S: Write attempt B objects
  B->>D: Lock, verify B and commit results
```

`runner.py` launches `execute.py` with a JSON request over stdin and consumes progress and output metadata on stdout. The parent enforces a deadline. Only small independent image transforms run concurrently in a child. Progress and terminal updates require the active token and SQL time. Completion checks the output count and prefix before inserting result metadata in the same transaction.

Failure n draws a uniform delay between half and all of min(RETRY_CAP, RETRY_BASE × 2^(n−1)). No slot sleeps for this delay. Promotion checks SQL time. Permanent input failure or exhausted attempts leave an inspectable FAILED job. Manual replay starts a new budget with existing history.

## Monitoring and limits

`telemetry.py` keeps an in-process histogram partitioned by status class. A single database statement calculates state counts, time to first claim, finished attempt time and active registrations. The dashboard and Prometheus use the same function. Terminal success and failure fractions exclude cancelled and active jobs. Operator authorization runs before aggregate queries.

See [state diagram and failure matrix](ARCHITECTURE.md), [schema](DATABASE.md) and [API contracts](API.md).

