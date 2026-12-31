# PostgreSQL schema

```mermaid
erDiagram
  users ||--o{ sessions : authenticates
  users ||--o{ files : owns
  users ||--o{ jobs : submits
  files ||--o{ jobs : supplies
  jobs ||--o{ results : publishes
  jobs ||--o{ attempts : executes
  jobs ||--o{ job_history : transitions
  jobs ||--o{ outbox : projects
  workers ||..o{ attempts : identifies
  garbage {
    string key PK
    timestamp due
  }
```

| Table | Key and invariant |
| --- | --- |
| users | Integer ID, unique email and password hash. |
| sessions | Refresh digest ID, user FK and indexed expiry. Rotation consumes the previous row. |
| files | Integer ID, owner FK, unique storage key, name, MIME, extension, size, optional checksum and logical deletion flag. |
| jobs | Owner and file FKs, JSON operations and parameters, bounded progress, constrained status and priority, nullable request key, fingerprint, attempt token and lease, retry count and deadline. |
| job_history | Ordered integer ID, job FK, status, reason and UTC recorded_at. Trigger-maintained. |
| attempts | UUID hex ID, job FK, logical worker ID, start and finish, outcome, reason, delay and cleanup flag. Worker references are logical. |
| results | Job FK, attempt token, type, object key, file name and metadata. Unique job and type for attempt-backed rows. |
| workers | Process ID string, status, last heartbeat and one representative job. Query attempts for all slots. |
| outbox | Job FK, state, failures, available_at and published_at. Indexed by state and availability. |
| garbage | Object key and indexed due time. Survives interrupted deletion. |

## Constraints and evolution

Revision 001 establishes or checks the legacy baseline. Revision 002 adds sessions, validation and transition history. Revision 003 adds delivery, attempt, deduplication and cleanup data. The current service checks revision 003 at startup. No schema upgrade was needed in Phase 3.

Owner/time and status/time indexes support lists. A unique owner and request key permits many null keys. The active fingerprint index supports unkeyed lookup under the admission lock. A partial unique index on unfinished attempts backs up the conditional claim. Numeric progress stays within 0–100. SQL timestamps represent UTC. The trigger records outbox rows in the same transaction as status changes.

Run `python -m tests.migrate` for the isolated upgrade and Alembic drift check. Fresh suites create separate databases. Stop old consumers before revision 003 because it requeues pre-lease work. Existing result rows may lack tokens. Back up and test restoration before any real upgrade. Migration history is forward-only. See [deployment checklist](DEPLOYMENT.md).

