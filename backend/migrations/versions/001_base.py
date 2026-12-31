"""Adopt only a matching legacy schema or create a fresh one."""

import sqlalchemy as sa
from alembic import op

revision = "001"
down_revision = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    present = set(inspector.get_table_names()) & set(columns)
    if present:
        if present != set(columns) or any(
            {c["name"] for c in inspector.get_columns(name)} != set(expected)
            for name, expected in columns.items()
        ):
            raise RuntimeError("Unexpected FileFlow schema. Review before migration.")
        return
    for statement in ddl:
        op.execute(statement)


def downgrade():
    raise RuntimeError("Forward-only baseline preserves existing data.")


columns = {
    "users": ["id", "email", "password_hash", "created_at"],
    "workers": ["id", "status", "current_job_id", "last_heartbeat", "created_at"],
    "files": [
        "id",
        "user_id",
        "original_name",
        "storage_key",
        "mime_type",
        "extension",
        "size",
        "created_at",
        "updated_at",
        "deleted",
    ],
    "jobs": [
        "id",
        "user_id",
        "file_id",
        "operations",
        "priority",
        "status",
        "progress",
        "retry_count",
        "max_retries",
        "error_message",
        "created_at",
        "started_at",
        "completed_at",
        "updated_at",
    ],
    "results": [
        "id",
        "job_id",
        "type",
        "storage_key",
        "file_name",
        "result_metadata",
        "created_at",
    ],
}
ddl = [
    """CREATE TABLE users (
	id SERIAL NOT NULL,
	email VARCHAR(255) NOT NULL,
	password_hash VARCHAR(255) NOT NULL,
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
	PRIMARY KEY (id)
)""",
    """CREATE UNIQUE INDEX ix_users_email ON users (email)""",
    """CREATE INDEX ix_users_id ON users (id)""",
    """CREATE TABLE workers (
	id VARCHAR(64) NOT NULL,
	status VARCHAR(32) NOT NULL,
	current_job_id INTEGER,
	last_heartbeat TIMESTAMP WITHOUT TIME ZONE NOT NULL,
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
	PRIMARY KEY (id)
)""",
    """CREATE INDEX ix_workers_heartbeat_status ON workers (last_heartbeat, status)""",
    """CREATE TABLE files (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	original_name VARCHAR(512) NOT NULL,
	storage_key VARCHAR(1024) NOT NULL,
	mime_type VARCHAR(128),
	extension VARCHAR(16),
	size INTEGER,
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
	deleted BOOLEAN NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE,
	UNIQUE (storage_key)
)""",
    """CREATE INDEX ix_files_id ON files (id)""",
    """CREATE INDEX ix_files_user_created ON files (user_id, created_at)""",
    """CREATE INDEX ix_files_user_id ON files (user_id)""",
    """CREATE TABLE jobs (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	file_id INTEGER NOT NULL,
	operations JSON NOT NULL,
	priority VARCHAR(16) NOT NULL,
	status VARCHAR(32) NOT NULL,
	progress FLOAT NOT NULL,
	retry_count INTEGER NOT NULL,
	max_retries INTEGER NOT NULL,
	error_message TEXT,
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
	started_at TIMESTAMP WITHOUT TIME ZONE,
	completed_at TIMESTAMP WITHOUT TIME ZONE,
	updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE,
	FOREIGN KEY(file_id) REFERENCES files (id) ON DELETE CASCADE
)""",
    """CREATE INDEX ix_jobs_file_id ON jobs (file_id)""",
    """CREATE INDEX ix_jobs_id ON jobs (id)""",
    """CREATE INDEX ix_jobs_priority ON jobs (priority)""",
    """CREATE INDEX ix_jobs_priority_created ON jobs (priority, created_at)""",
    """CREATE INDEX ix_jobs_status ON jobs (status)""",
    """CREATE INDEX ix_jobs_status_created ON jobs (status, created_at)""",
    """CREATE INDEX ix_jobs_user_created ON jobs (user_id, created_at)""",
    """CREATE INDEX ix_jobs_user_id ON jobs (user_id)""",
    """CREATE TABLE results (
	id SERIAL NOT NULL,
	job_id INTEGER NOT NULL,
	type VARCHAR(64) NOT NULL,
	storage_key VARCHAR(1024) NOT NULL,
	file_name VARCHAR(512),
	result_metadata JSON,
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(job_id) REFERENCES jobs (id) ON DELETE CASCADE
)""",
    """CREATE INDEX ix_results_id ON results (id)""",
    """CREATE INDEX ix_results_job_id ON results (job_id)""",
]
