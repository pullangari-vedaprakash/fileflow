# Security boundaries

| Risk | Implemented control | Remaining responsibility |
| --- | --- | --- |
| Session theft | bcrypt, HS256 access JWT bound to a database session, one-use refresh digest, expiry, revocation and HTTP-only cookie | Use unique high-entropy secrets, HTTPS and secure cookies. Verify third-party cookie policy. |
| Cross-account requests | Owner filters on files, jobs, attempts and results. First socket frame must authenticate the requested user. Session checks continue during delivery. | Restrict exact CORS origins and trusted proxy addresses. Avoid credentials in query strings. |
| Excess requests | Redis Lua counter per user or IP and transactionally serialized pending limits | Windows allow boundary bursts. Redis data loss resets counters. Configure edge limits and the actual client IP chain. |
| Untrusted content | Size, extension, signature, parser, parameter and checksum checks. Killable subprocess with Linux CPU and address limits. | Native parsers and API validation still consume resources. The child shares application privileges. |
| Storage access | Private UUID keys, separate staging and attempt paths, verified copy, owner-authorized signed downloads | Treat links as bearer capabilities until expiry. Configure least privilege, staging expiration and provider CORS. |
| Injection and leakage | Bound ORM values, static aggregate SQL, hidden SQL parameters, route-name logging and no production Uvicorn access log | Review proxy and third-party logs separately. Never export .env, tokens or signed URLs. |
| System telemetry | Dedicated MONITOR_TOKEN, constant-time comparison, no-store data endpoints, dashboard token held only in page memory | Leave disabled when unused. Keep the dashboard behind TLS and a restricted network. Rotate separately from JWT_SECRET. |

## Dependency disposition

The [reviewed Pillow advisory](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) affects ImageMath arithmetic. The local package index check returned Pillow 13.0.0 as latest. pip-audit still listed CVE-2026-137940 without a fixed version. FileFlow calls no ImageMath operators. API validation and worker decoders allow only JPEG, PNG and WebP. The regression suite submits a TIFF disguised as PNG and checks decoder restrictions. This reduces exposure and leaves the underlying package finding open.

`tests/audit.py` allows only this finding on that exact Pillow version while no fix is listed. It warns and fails if the feed reports a patch, any other issue or skipped packages. Replace the pin as soon as a fix passes decoder, worker, browser and Docker regression checks. Remove the exception then. npm audit checks frontend dependencies including build tools. These scans exclude OS image layers and provider configurations.

## Operational logging

Request IDs are random. Client correlation IDs must parse as UUIDs. The API records the logical job link on creation and duplicate receipt. Workers emit claims and finishes with job, attempt, worker, operation, duration and sanitized outcome. No request bodies, raw URLs or authentication headers are included in these application events. Avoid adding arbitrary exception strings or user-supplied filenames to event fields.

