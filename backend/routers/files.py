import asyncio
import hashlib
import uuid
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from threading import Lock

import pymupdf
from auth import database_dependency, user_dependency
from config import get_settings
from fastapi import APIRouter, HTTPException, Query, Request, UploadFile
from minio.error import S3Error
from models import File, Garbage, Job, User, utc_now
from PIL import Image
from pydantic import BaseModel, Field
from redis.exceptions import RedisError
from schemas import FileOut
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from storage import storage

router = APIRouter()
pdf_lock = Lock()

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".pdf", ".webp"}
settings = get_settings()
MAX_FILE_SIZE = settings.max_file_mb * 1024 * 1024  # 50 MB

ALLOWED_MIME_TYPES = {
    ".jpg": {"image/jpeg", "image/pjpeg"},
    ".jpeg": {"image/jpeg", "image/pjpeg"},
    ".png": {"image/png"},
    ".webp": {"image/webp"},
    ".pdf": {"application/pdf", "application/x-pdf"},
}


def validate_file_signature(content: bytes, ext: str) -> bool:
    """Validate magic bytes against expected file extension."""
    if len(content) < 4:
        return False
    if ext in {".jpg", ".jpeg"}:
        return content.startswith(b"\xff\xd8\xff")
    elif ext == ".png":
        return content.startswith(b"\x89PNG\r\n\x1a\n")
    elif ext == ".webp":
        return (
            content.startswith(b"RIFF")
            and len(content) >= 12
            and content[8:12] == b"WEBP"
        )
    elif ext == ".pdf":
        return content.startswith(b"%PDF-")
    return False


def validate(content, ext):
    if not 0 < len(content) <= MAX_FILE_SIZE or not validate_file_signature(
        content, ext
    ):
        raise HTTPException(400, "Invalid file signature or size (maximum 50 MB)")
    try:
        if ext == ".pdf":
            with pdf_lock, pymupdf.open(stream=content, filetype="pdf") as doc:
                if doc.needs_pass or not 1 <= len(doc) <= 500:
                    raise ValueError()
                _ = doc[0].rect
        else:
            with Image.open(BytesIO(content), formats=("JPEG", "PNG", "WEBP")) as image:
                if image.width * image.height > 25_000_000 or getattr(
                    image, "is_animated", False
                ):
                    raise ValueError()
                image.verify()
    except (
        OSError,
        ValueError,
        RuntimeError,
        SyntaxError,
        Image.DecompressionBombError,
        pymupdf.FileDataError,
    ):
        raise HTTPException(400, "Unsupported, damaged or oversized document")
    return hashlib.sha256(content).hexdigest()


def filename(name):
    safe = Path(name.replace(chr(92), "/")).name
    ext = Path(safe).suffix.lower()
    if (
        ext not in ALLOWED_EXTENSIONS
        or len(safe) > 512
        or any(ord(c) < 32 for c in safe)
    ):
        raise HTTPException(400, "Expected a JPG, PNG, WebP or PDF filename")
    return safe, ext


def cache_key(uid):
    return f"{settings.namespace}:file-count:{uid}"


async def invalidate(client, uid):
    try:
        await client.delete(cache_key(uid))
    except RedisError:
        # Count is a non-authoritative dashboard hint with a bounded lifetime.
        pass


def garbage(key):
    return Garbage(
        key=key, due=utc_now() + timedelta(seconds=settings.retention_seconds)
    )


async def persist(name, content, user, db, client, mime=None):
    safe, ext = filename(name)
    if mime and mime not in ALLOWED_MIME_TYPES[ext] | {
        "application/octet-stream",
        "binary/octet-stream",
    }:
        raise HTTPException(400, "Mismatched media type")
    checksum = await asyncio.to_thread(validate, content, ext)
    key = f"users/{user.id}/files/{uuid.uuid4().hex}{ext}"
    # Register a possible orphan before the write, disarm it with the file commit.
    pending = garbage(key)
    db.add(pending)
    await db.commit()
    await db.execute(
        text("SELECT pg_advisory_xact_lock(13287,:owner)"), {"owner": user.id}
    )
    existing = await db.scalar(
        select(File)
        .where(
            File.user_id == user.id,
            File.original_name == safe,
            File.checksum == checksum,
            File.deleted.is_(False),
        )
        .with_for_update()
    )
    await db.delete(pending)
    if existing:
        await db.commit()
        return existing
    mime = min(ALLOWED_MIME_TYPES[ext])
    await asyncio.to_thread(
        storage.upload_file, key, BytesIO(content), len(content), mime
    )
    item = File(
        user_id=user.id,
        original_name=safe,
        storage_key=key,
        mime_type=mime,
        extension=ext,
        size=len(content),
        checksum=checksum,
    )
    db.add(item)
    # A lost commit response may still mean success. Preserve the object for reconciliation.
    await db.commit()
    await invalidate(client, user.id)
    return item


@router.post("/upload", response_model=FileOut, status_code=201)
async def upload(
    request: Request,
    file: UploadFile,
    user: User = user_dependency,
    db: AsyncSession = database_dependency,
):
    return await persist(
        file.filename or "",
        await file.read(MAX_FILE_SIZE + 1),
        user,
        db,
        request.app.state.redis,
        file.content_type,
    )


class Upload(BaseModel):
    name: str = Field(max_length=512)
    size: int = Field(gt=0, le=MAX_FILE_SIZE)


@router.post("/presign")
async def presign(
    data: Upload,
    user: User = user_dependency,
    db: AsyncSession = database_dependency,
):
    filename(data.name)
    upload_id = uuid.uuid4()
    key = f"staging/{user.id}/{upload_id}"
    db.add(garbage(key))
    await db.commit()
    url = storage.signer.presigned_put_object(
        storage.bucket, key, expires=timedelta(minutes=5)
    )
    return {"upload_id": upload_id, "url": url}


@router.post("/complete/{upload_id}", response_model=FileOut, status_code=201)
async def complete(
    request: Request,
    upload_id: uuid.UUID,
    data: Upload,
    user: User = user_dependency,
    db: AsyncSession = database_dependency,
):
    key = f"staging/{user.id}/{upload_id}"
    try:
        info = await asyncio.to_thread(storage.client.stat_object, storage.bucket, key)
        if info.size != data.size:
            await asyncio.to_thread(storage.delete_file, key)
            raise HTTPException(400, "Unexpected upload size")
        content = await asyncio.to_thread(storage.download_file, key)
        if len(content) != data.size:
            await asyncio.to_thread(storage.delete_file, key)
            raise HTTPException(400, "Upload changed")
    except S3Error as exc:
        if exc.code not in ("NoSuchKey", "NoSuchObject", "NoSuchBucket"):
            raise
        raise HTTPException(404, "Upload missing")
    # Persist the exact validated bytes under a new, never client-writable key.
    try:
        return await persist(data.name, content, user, db, request.app.state.redis)
    finally:
        await asyncio.to_thread(storage.delete_file, key)


@router.get("/", response_model=list[FileOut])
async def list_files(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    q: str = Query("", max_length=128),
    user: User = user_dependency,
    db: AsyncSession = database_dependency,
):
    return (
        await db.scalars(
            select(File)
            .where(
                File.user_id == user.id,
                File.deleted.is_(False),
                File.original_name.icontains(q, autoescape=True),
            )
            .order_by(File.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ).all()


async def owned(file_id, user, db, lock=False):
    query = select(File).where(
        File.id == file_id, File.user_id == user.id, File.deleted.is_(False)
    )
    item = await db.scalar(query.with_for_update() if lock else query)
    if not item:
        raise HTTPException(404, "File not found")
    return item


@router.get("/count")
async def count(
    request: Request,
    user: User = user_dependency,
    db: AsyncSession = database_dependency,
):
    client = request.app.state.redis
    key = cache_key(user.id)
    try:
        cached = await client.get(key)
        if cached is not None:
            return {"count": int(cached)}
    except (RedisError, ValueError):
        pass
    value = await db.scalar(
        select(func.count(File.id)).where(
            File.user_id == user.id, File.deleted.is_(False)
        )
    )
    try:
        await client.set(key, str(value), ex=settings.cache_seconds)
    except RedisError:
        pass
    return {"count": value}


@router.get("/{file_id}", response_model=FileOut)
async def get_file(
    file_id: int,
    user: User = user_dependency,
    db: AsyncSession = database_dependency,
):
    return await owned(file_id, user, db)


@router.get("/{file_id}/download")
async def download(
    file_id: int,
    user: User = user_dependency,
    db: AsyncSession = database_dependency,
):
    item = await owned(file_id, user, db)
    return {"download_url": storage.get_presigned_url(item.storage_key, 600)}


@router.delete("/{file_id}", status_code=204)
async def remove(
    request: Request,
    file_id: int,
    user: User = user_dependency,
    db: AsyncSession = database_dependency,
):
    item = await owned(file_id, user, db, True)
    if await db.scalar(
        select(Job.id).where(
            Job.file_id == item.id,
            Job.status.in_(["PROCESSING", "QUEUED", "RETRY_WAIT"]),
        )
    ):
        raise HTTPException(409, "Wait for active jobs or cancel queued jobs")
    key = item.storage_key
    db.add(Garbage(key=key, due=utc_now()))
    item.deleted = True
    await db.commit()
    await invalidate(request.app.state.redis, user.id)
    # Idempotent removal. If interrupted, the cleanup worker owns the tombstone.
    await asyncio.to_thread(storage.delete_file, key)
    await db.execute(delete(Garbage).where(Garbage.key == key))
    await db.commit()
