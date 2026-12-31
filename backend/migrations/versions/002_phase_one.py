"""Add sessions, request options, checksums and a transactional history."""

import sqlalchemy as sa
from alembic import op

revision = "002"
down_revision = "001"


def upgrade():
    op.add_column("files", sa.Column("checksum", sa.String(64)))
    op.add_column(
        "jobs", sa.Column("parameters", sa.JSON, nullable=False, server_default="{}")
    )
    op.create_check_constraint(
        "valid_priority", "jobs", "priority IN ('LOW','NORMAL','HIGH')"
    )
    op.create_check_constraint("progress_range", "jobs", "progress BETWEEN 0 AND 100")
    op.create_check_constraint(
        "valid_status",
        "jobs",
        "status IN ('QUEUED','PROCESSING','RETRY_WAIT','COMPLETED','FAILED','CANCELLED')",
    )
    op.create_table(
        "sessions",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("expires", sa.DateTime, nullable=False),
    )
    op.create_index("ix_sessions_expires", "sessions", ["expires"])
    op.create_table(
        "job_history",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "job_id",
            sa.Integer,
            sa.ForeignKey("jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("reason", sa.Text),
        sa.Column("recorded_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_job_history_job_id", "job_history", ["job_id"])
    op.execute("""INSERT INTO job_history(job_id,status,recorded_at)
                  SELECT id,status,updated_at FROM jobs""")
    op.execute("""CREATE FUNCTION fileflow_transition() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP = 'UPDATE' THEN
        IF NEW.status = OLD.status THEN RETURN NEW; END IF;
        IF NOT (
          (OLD.status='QUEUED' AND NEW.status IN ('PROCESSING','CANCELLED','FAILED')) OR
          (OLD.status='PROCESSING' AND NEW.status IN ('COMPLETED','RETRY_WAIT','FAILED','QUEUED')) OR
          (OLD.status='RETRY_WAIT' AND NEW.status IN ('QUEUED','FAILED')) OR
          (OLD.status='FAILED' AND NEW.status='QUEUED')
        ) THEN RAISE EXCEPTION 'Invalid job transition'; END IF;
      END IF;
      INSERT INTO job_history(job_id,status,reason,recorded_at)
        VALUES (NEW.id,NEW.status,NEW.error_message,timezone('UTC',clock_timestamp()));
      RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER job_transition AFTER INSERT OR UPDATE OF status ON jobs
                  FOR EACH ROW EXECUTE FUNCTION fileflow_transition()""")


def downgrade():
    raise RuntimeError("Restore a reviewed backup to preserve history and sessions.")
