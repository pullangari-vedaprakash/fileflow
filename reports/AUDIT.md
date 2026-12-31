# Baseline at a2d3f08 plus local edits
Reviewed tracked tree, README and architecture notes, services, dependencies, clients, deployment files and tests. Existing edits cover token checks on sockets, client token forwarding, production settings, requirements and a new socket test.
|Area|Baseline evidence and disposition|
|---|---|
|Verified read-only|Neon accepted a read-only transaction. All five mapped tables had expected column names. R2 bucket HEAD succeeded. Vercel returned 200. These checks do not prove write permissions or application behavior.|
|Unverified|TLS Redis ping raised ConnectionError. Render health exceeded 16 seconds. No cloud jobs or migrations.|
|Implemented, reuse|React pages and selectors, FastAPI ownership filters, bcrypt, SQLAlchemy relationships and indexes, MinIO SDK, sorted-set aging, conditional claim, Pillow and PyMuPDF transforms, heartbeat and recovery, pytest. Runtime acceptance pending.|
|Partial|Logout returns success without revocation. JWT in URL and localStorage. Wildcard CORS. Unbounded reads and signature-only validation. Blocking work on event loop. Manual retry exhausted on normal failure. Pub/Sub disconnect loses state. Unpaged lists.|
|Missing|Migration history, refresh rotation, checksums, verified direct upload, original deletion, options and timeout, durable state history, file library and result previews.|
|Local hazards|Tests inherit cloud credentials, delete test accounts and use the live queue. Worker Docker paths incorrect. Compose includes .env and internal signed URL host. Tailwind uses runtime CDN. Startup runs DDL.|
|Deferred risks|Commit then enqueue, pop before claim, stale recovery before commit and no fencing. No guaranteed delivery or exactly-once execution.|

Existing environment keys are DATABASE_URL, REDIS_URL (backend file), MINIO_ENDPOINT, MINIO_ACCESS_KEY, MINIO_SECRET_KEY, MINIO_BUCKET, MINIO_SECURE and JWT_SECRET. Root settings override duplicate backend keys. No values recorded. See ROADMAP.md for sequence.
