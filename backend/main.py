import asyncio
from contextlib import asynccontextmanager

import telemetry
import websocket
from config import get_settings
from database import engine, init_db
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from limits import rate
from minio.error import MinioException
from routers import auth, files, jobs, results
from sqlalchemy.exc import SQLAlchemyError
from urllib3.exceptions import HTTPError


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.redis = jobs.redis_client
    await init_db()
    # Start background Redis subscriber for real-time WebSocket job updates
    subscriber_task = asyncio.create_task(websocket.redis_subscriber())
    yield
    subscriber_task.cancel()
    try:
        await subscriber_task
    except asyncio.CancelledError:
        pass
    await jobs.redis_client.aclose()
    await engine.dispose()


app = FastAPI(
    title="FileFlow API",
    description="Distributed asynchronous file-processing platform with priority aging",
    version="1.0.0",
    lifespan=lifespan,
)


app.state.redis = jobs.redis_client


@app.exception_handler(OSError)
@app.exception_handler(MinioException)
@app.exception_handler(HTTPError)
@app.exception_handler(SQLAlchemyError)
async def unavailable(request: Request, exc: Exception):
    telemetry.event(
        "dependency_error",
        error=type(exc).__name__,
        correlation_id=request.state.correlation,
    )
    return JSONResponse(
        {
            "detail": "Storage or database unavailable. Check your latest activity before retrying."
        },
        status_code=503,
    )


@app.exception_handler(RequestValidationError)
async def invalid(request: Request, exc: RequestValidationError):
    error = exc.errors()[0]
    return JSONResponse(
        {"detail": f"{error['loc'][-1]} - {error['msg']}"}, status_code=422
    )


@app.middleware("http")
async def origin_guard(request: Request, call_next):
    origin = request.headers.get("origin")
    if (
        request.method not in {"GET", "HEAD", "OPTIONS"}
        and origin
        and origin not in get_settings().cors_origins.split(",")
    ):
        return JSONResponse({"detail": "Unexpected origin"}, status_code=403)
    path = request.url.path.rstrip("/")
    if request.method == "POST":
        limit = (
            get_settings().max_file_mb * 1024**2 + 65536
            if path.endswith("/files/upload")
            else 65536
        )
        length = request.headers.get("content-length", "")
        if not length.isdecimal():
            return JSONResponse({"detail": "Content-Length required"}, status_code=411)
        if len(length) > 12 or int(length) > limit:
            return JSONResponse({"detail": "Request too large"}, status_code=413)
        if path.endswith(
            (
                "/auth/register",
                "/auth/login",
                "/auth/refresh",
                "/files/upload",
                "/files/presign",
            )
        ):
            ip = request.client.host if request.client else "unknown"
            try:
                await rate(
                    request.app.state.redis,
                    f"ip:{ip}:{path.split('/')[-1]}",
                    get_settings().auth_per_minute,
                )
            except HTTPException as exc:
                return JSONResponse(
                    {"detail": exc.detail},
                    status_code=exc.status_code,
                    headers=exc.headers,
                )
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins.split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID", "X-Correlation-ID", "Retry-After"],
)

# Support both /api/<resource> (frontend convention) and /<resource> (standard REST spec)
for prefix in ["/api", ""]:
    app.include_router(auth.router, prefix=f"{prefix}/auth", tags=["auth"])
    app.include_router(files.router, prefix=f"{prefix}/files", tags=["files"])
    app.include_router(jobs.router, prefix=f"{prefix}/jobs", tags=["jobs"])
    app.include_router(results.router, prefix=f"{prefix}/results", tags=["results"])

app.include_router(websocket.router)
app.include_router(telemetry.router)
app.middleware("http")(telemetry.observe)


@app.get("/")
async def root():
    return {
        "service": "FileFlow API",
        "status": "online",
        "version": "1.0.0",
    }


@app.get("/health")
async def health():
    return {"status": "ok"}
