"""Durable delivery, fenced attempts and cleanup. Stop old workers before upgrade."""

from alembic import op

revision = "003"
down_revision = "002"


def upgrade():
    for statement in [
        """ALTER TABLE jobs ADD request_key varchar(128), ADD fingerprint varchar(64),
        ADD attempt_id varchar(32), ADD lease_until timestamp, ADD retry_at timestamp""",
        "CREATE UNIQUE INDEX uq_user_request ON jobs(user_id,request_key)",
        "CREATE INDEX ix_active_fingerprint ON jobs(user_id,fingerprint,status)",
        "CREATE INDEX ix_jobs_lease_until ON jobs(lease_until)",
        "CREATE INDEX ix_jobs_retry_at ON jobs(retry_at)",
        "ALTER TABLE results ADD attempt_id varchar(32)",
        "CREATE UNIQUE INDEX uq_job_output ON results(job_id,type) WHERE attempt_id IS NOT NULL",
        """CREATE TABLE attempts(id varchar(32) PRIMARY KEY,job_id integer NOT NULL REFERENCES jobs ON DELETE CASCADE,
          worker_id varchar(64) NOT NULL, started_at timestamp NOT NULL,finished_at timestamp,
          outcome varchar(32) NOT NULL, reason varchar(256),delay double precision,cleaned boolean NOT NULL DEFAULT false)""",
        "CREATE UNIQUE INDEX uq_active_attempt ON attempts(job_id) WHERE finished_at IS NULL",
        "CREATE INDEX ix_attempts_job_id ON attempts(job_id)",
        """CREATE TABLE outbox(id serial PRIMARY KEY,job_id integer NOT NULL REFERENCES jobs ON DELETE CASCADE,
        state varchar(16) NOT NULL,failures integer NOT NULL,available_at timestamp NOT NULL,published_at timestamp)""",
        "CREATE INDEX ix_outbox_job_id ON outbox(job_id)",
        "CREATE INDEX ix_dispatch ON outbox(state,available_at)",
        "CREATE TABLE garbage(key varchar(1024) PRIMARY KEY,due timestamp NOT NULL)",
        "CREATE INDEX ix_garbage_due ON garbage(due)",
        """UPDATE jobs SET status='QUEUED',progress=0,started_at=NULL WHERE status IN ('PROCESSING','RETRY_WAIT')""",
        """INSERT INTO outbox(job_id,state,failures,available_at)
           SELECT id,'PENDING',0,timezone('UTC',now()) FROM jobs WHERE status='QUEUED'""",
        """CREATE FUNCTION fileflow_dispatch() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP='INSERT' OR NEW.status IS DISTINCT FROM OLD.status THEN
            INSERT INTO outbox(job_id,state,failures,available_at)
              VALUES (NEW.id,'PENDING',0,timezone('UTC',clock_timestamp()));
          END IF;
          RETURN NEW;
        END $$""",
        """CREATE TRIGGER job_outbox AFTER INSERT OR UPDATE OF status ON jobs
          FOR EACH ROW EXECUTE FUNCTION fileflow_dispatch()""",
    ]:
        op.execute(statement)


def downgrade():
    raise RuntimeError("Forward-only migration. Restore a verified backup.")
