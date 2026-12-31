# API contracts

Local origin is `http://localhost:58080`. Use `/api` before the paths in this table. Unprefixed aliases remain available. See [local OpenAPI](http://localhost:58080/docs) for exact response models and validation. Send JSON unless specified. Protected requests use an access JWT in the Authorization Bearer header.

| Method and path | Request and response |
| --- | --- |
| POST /auth/register or /auth/login | Email and password. Returns access_token and sets the ff_refresh HTTP-only cookie. Registration returns 201. |
| POST /auth/refresh or /auth/logout | Include cookies and send an empty JSON object. Refresh rotates the session. Logout revokes it. |
| GET /auth/me | Current account. |
| POST /files/upload | Multipart field file. Returns 201 and verified file metadata. |
| POST /files/presign | JSON name and size. Returns upload_id and a short-lived PUT url. PUT only to that returned destination. |
| POST /files/complete/{upload_id} | Repeat name and size after PUT. Only the verified file ID can be used for processing. |
| GET /files/ or /files/count | Owner list using limit, offset and optional name search q, or cached count. |
| GET /files/{id} or /files/{id}/download | Metadata or download_url. |
| DELETE /files/{id} | Returns 204. Active inputs conflict. Completed results remain. |
| POST /jobs/ | Returns 201 and a job. Reuse the same Idempotency-Key for transport retries. Different payload with the same key returns 409. |
| GET /jobs/ | limit defaults to 50, maximum 100. offset starts at zero. Use state=FAILED to inspect dead letters. |
| GET /jobs/{id} | Status, operations, progress, deadlines and timestamps. |
| GET /jobs/{id}/history or /attempts under the same job | Ordered state changes or individual executions, outcomes, delays and reasons. |
| GET /jobs/{id}/results | Owner-scoped result metadata and download links. |
| POST /jobs/{id}/cancel or /retry under the same job | Cancel only QUEUED. Retry only FAILED with a live original and available capacity. |
| GET /results/{id}/download | Fresh signed download_url, type and name. |

Example image request

```json
{"file_id":42,"operations":["resize","compress","thumbnail"],"parameters":{"width":800,"height":600,"quality":75,"thumbnail":160},"priority":"HIGH"}
```

PDF operations are extract_text and generate_preview. Priorities are LOW, NORMAL and HIGH. Treat naive database timestamps as UTC. File reads and result reads return 404 for inaccessible IDs. Expect 400 for invalid actions, 401 for invalid sessions, 403 for rejected origins or operator access, 411 for missing length, 413 for oversized requests and 422 for schema violations. Respect Retry-After on 429 or capacity 503. After ambiguous submission failure, replay the same key and query state.

## Outside /api

- Connect to `/ws/{user_id}` over WS locally or WSS when hosted. Send the access token as the first text frame within five seconds. Expect ready, job_update and ping. On close code 4001 refresh credentials. Resynchronize via REST on reconnect and terminal events.
- GET /health and /health/live check the process. GET /health/ready checks schema, Redis and bucket access within three seconds. 503 means traffic should be withheld.
- GET /ops serves the dashboard shell. GET /ops/data and /metrics require a dedicated operator bearer. Neither accepts a regular user JWT. Use the returned X-Request-ID and X-Correlation-ID for support. Never share a signed URL.

