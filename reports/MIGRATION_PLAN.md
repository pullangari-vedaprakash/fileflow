# FileFlow migration approval packet · 31 December 2026

> Historical preflight. See [release results](FINAL_RELEASE_ACCEPTANCE.md) for the completed cutover and current operating state.

**Hold production changes.** A real Neon backup has been restored, migrated and recovered locally. No hosted row, service, configuration, secret or queue was changed. No worker was started against the managed database. No push or deployment occurred. Account-specific quota headroom is still unconfirmed.

## Backup and recovery evidence

- [Backup utility](../tools/neon_backup.py) used PostgreSQL 18 pg_dump in custom format against the direct Neon endpoint with verify-full TLS and read-only defaults. The original connection settings remain intact.
- Local archive `.private/preflight-20261231.dump.dpapi` and SHA-256 sidecar `.private/preflight-20261231.dump.sha256` are Git-ignored. Plain archive size was 22,205 bytes. Windows DPAPI encryption uses the current Windows user profile. Decryption, digest, PostgreSQL archive catalog and two independent restores passed. Keep this profile and machine available. The backup does not cover cluster roles, provider settings, Redis or R2. It is not a portable off-site backup.
- [Rehearsal utility](../tools/rehearse.py) restored into an ephemeral password-protected PostgreSQL 18 instance on loopback with temporary storage. Restore used a single transaction, without restoring owner or ACL settings. A read-only repeatable-read Neon snapshot matched every original field in the five application tables. Rehearsal instances were removed.
- R2 HEAD checks distinguished missing keys from permission errors. No object bytes were altered. Three objects matched their recorded sizes. File integrity and processing success cannot be inferred from size alone.
- Tested transactional rollback of legacy normalization and the disposition update. The latter rolled back its trigger-generated history. After successful migration a separate database restored from the same encrypted archive matched all original rows and had no Alembic marker. This is local recovery evidence. It does not test a hosted failover or managed-role restoration.

| Table | Original | Migrated | Recovery |
| --- | ---: | ---: | ---: |
| users | 19 | 19 | 19 |
| files | 43 | 43 | 43 |
| jobs | 31 | 31 | 31 |
| results | 31 | 31 | 31 |
| workers | 10 | 10 | 10 |

All original IDs and columns compared equal after migration except the four authorized fields on the twelve jobs below. The legacy database lacked job_history. Revision 002 records one baseline event for each of the 31 jobs. The disposition adds 12 failure events for 43 history rows. No fictitious execution attempts or retroactive events are generated. Prior error fields remain recoverable from the backup. The new history cannot reconstruct transitions absent from the legacy database.

## Exact change order for approval

1. **Freeze and verify.** Confirm free capacity and obtain explicit migration approval. Stop legacy writers, scheduled tasks and workers. Ensure the old deployment cannot auto-restart into the queue. Keep all new consumers and coordinators stopped. Never rely on a new namespace alone. Take a fresh uniquely named encrypted backup after the freeze and repeat comparison and restore. Confirm object inventory and backup availability, owners, absence of results for the 15 jobs and unchanged job IDs, states and source keys. Stop on drift, unknown storage errors, partial backup, or any missing approval.
2. **Normalize the five legacy tables.** Run the reviewed normalization transaction in [rehearse.py](../tools/rehearse.py) against the approved target only as a separately reviewed migration step. The utility itself is local-only for DDL. Lock out competing writers and abort on nulls or unexpected constraints. Apply SET NOT NULL to users.created_at, workers.status/last_heartbeat/created_at, files.created_at/updated_at/deleted, jobs.priority/status/progress/retry_count/max_retries/created_at/updated_at and results.type/created_at. Recreate the four foreign keys with their existing names and ON DELETE CASCADE for files.user_id → users, jobs.user_id → users, jobs.file_id → files, results.job_id → jobs. This changes future parent-delete behavior. No record is deleted by this migration.
3. **Normalize indexes.** Add ix_jobs_priority on jobs(priority). The restored copy revealed two descending legacy indexes absent from the synthetic fixture. Replace ix_files_user_created and ix_jobs_user_created with ascending (user_id, created_at) indexes matching the models. The first rehearsal correctly failed Alembic drift validation before this correction.
4. **Upgrade only through 002.** Use the direct TLS connection, verified target and maintenance window. [001](../backend/migrations/versions/001_base.py) adopts the existing tables. [002](../backend/migrations/versions/002_phase_one.py) adds files.checksum, jobs.parameters, priority/progress/status checks, sessions, job_history, indexes and the transition trigger. Confirm the 31 baseline rows before proceeding.
5. **Apply disposition before 003.** Within a locked transaction revalidate the exact reviewed set, with 7 queued and 5 processing missing-input jobs. Only NoSuchKey qualifies. Execute the following reviewed update, compare returned IDs as a set, verify 12 history events with this reason and roll back on any mismatch. No other fields change.

```sql
UPDATE jobs
SET status = 'FAILED',
    error_message = 'INPUT_NOT_FOUND',
    completed_at = timezone('UTC', now()),
    updated_at = timezone('UTC', now())
WHERE id IN (7,10,13,14,17,18,23,24,29,30,35,36)
  AND status IN ('QUEUED','PROCESSING')
RETURNING id;
```

Jobs **1, 6 and 9** retain QUEUED with no direct update. The retry API rejects INPUT_NOT_FOUND with 409. Both React retry controls exclude these records. A new verified upload and new job are required. The database itself still permits privileged manual repair. No automated retry is scheduled for these failures.

6. **Apply [003](../backend/migrations/versions/003_delivery.py).** Add request keys, fingerprints, leases, attempt tokens, retry deadlines, results.attempt_id, attempts, outbox, garbage, uniqueness and dispatch indexes and the outbox trigger. Confirm there are no unexpected PROCESSING or RETRY_WAIT rows before this revision because it requeues them. The rehearsal produced exactly three pending job IDs, 1, 6 and 9, and zero attempts. No event was published to Redis. Alembic check then reported no drift.
7. **Acceptance before any release.** Repeat all preservation comparisons, job counts, history checks, privileges and integrity checks against the frozen backup. Keep workers disabled. Obtain approval for repository push and hosted rollout separately. Prevent automatic deployment from Git integration until ready. Verify staged API readiness, session refresh, WebSocket and R2 access before allowing traffic.
8. **Controlled processing.** Production worker startup is denied by default in worker/worker.py. Use one authorized process only after the database and disposition checks pass. Set MANAGED_WORKER_ENABLED=true in that process alone, with one slot, cleanup disabled, the reviewed namespace and no unrelated submissions. The coordinator starts inside this worker. It can consume all three queued jobs sequentially. Monitor each attempt, outbox, result and error. Stop gracefully and verify OFFLINE, then clear the opt-in. Keep API admission closed during this window. Do not enable a managed worker in debug mode.

## Rollback procedure

Before a transaction commits, roll it back and compare counts. After a committed revision, halt writes and consumers, preserve the failed state and reconcile any post-snapshot writes and external outputs. Restore the verified archive to a separate approved empty database, validate original counts, fields, role grants, sequences and ownership, then switch the compatible legacy application only after recovery review. Keep the failed database and object evidence intact. Never use destructive downgrade, blanket Redis flush or overwrite the only copy. A hosted recovery target must fit the confirmed plan or remain blocked.

## Final regression evidence

44 Python tests passed in 62.98 seconds, including the terminal retry and disabled-worker guards. Ruff lint and formatting passed on 60 files. ESLint, three Node tests and the 118-module Vite production build passed. npm audit reported zero findings. Vite ignored two React Router module directives. Git diff whitespace checks passed. Gitleaks reported zero leaks over seven local commits and the prospective file set. The separate exact-value scan found no configured credential matches.

## Configuration, security and headroom

- Root and backend ignored environments match. Production settings parsed with debug off, HTTPS frontend origin, secure cross-site cookie mode, separate JWT and monitoring secrets, one slot and the managed worker switch off. The Render manifest's explicit settings matched. Hosted secret values, provider auto-deploy switches and effective service plans require dashboard confirmation. Only the public API base goes to Vercel.
- Published limits are in [cloud verification](CLOUD_VERIFICATION.md). Check [Neon](https://neon.com/docs/introduction/plans) storage, branch capacity and CU-hours for backup and restore, [Upstash](https://upstash.com/docs/redis/overall/billing) remaining commands and bandwidth, [R2](https://developers.cloudflare.com/r2/pricing/) storage and Class A/B requests, [Render](https://render.com/docs/free) shared hours and bandwidth, and [Vercel](https://vercel.com/docs/plans/hobby) transfer and build usage. Application credentials do not reveal remaining balances. No free capacity is assumed and no paid service is authorized.
- [Pillow advisory](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) remains unpatched at the current release 13.0.0. The last runtime inventory rescan returned only CVE-2026-137940. The application avoids ImageMath and restricts decoders to JPEG, PNG and WebP. Keep the disguised TIFF test, input limits, process deadlines and Linux resource caps. The narrow audit exception must be removed when patched. Scan the final built images again before release.
- Git history and working candidates were scanned offline for known credentials and with Gitleaks. The environment files, temporary override and encrypted archive are ignored. Only public templates and isolated development settings are intended for Git. Review the exact staged diff and repeat scans before an approved push. No scanning method proves absence of all possible secrets.

